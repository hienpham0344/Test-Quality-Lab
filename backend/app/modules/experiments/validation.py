from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Any

from app.core.exceptions import AppError, ErrorCode
from app.core.srs_contracts import MAX_PLANNED_RUNS, MAX_TARGET_FUNCTIONS
from app.infrastructure.llm import ProviderId, validate_model_id
from app.modules.datasets.models import DatasetVersion
from app.modules.datasets.service import with_source_origin
from app.modules.experiments.frozen import FrozenTargetKey, target_key_from_row
from app.modules.experiments.schemas import ExperimentConfigInput, ModelTargetInput
from app.modules.prompts.models import StrategyCode
from app.modules.sources.policy import inspect_python

_STRATEGY_ORDER = {code: idx for idx, code in enumerate(StrategyCode)}


@dataclass(frozen=True)
class ExtractedFunction:
    name: str
    line: int
    end_line: int
    signature: str
    docstring: str
    code: str


@dataclass(frozen=True)
class NormalizedExperimentConfig:
    config: ExperimentConfigInput
    function_names: list[str]
    models: list[ModelTargetInput]
    strategies: list[StrategyCode]
    run_count: int


def extract_ast_function_map(source_code: str) -> dict[str, ExtractedFunction]:
    """Statically parse top-level functions without executing untrusted code."""
    try:
        tree = ast.parse(source_code)
    except SyntaxError as exc:
        raise AppError(
            ErrorCode.INPUT_INVALID,
            f"Invalid Python syntax at line {exc.lineno}",
            {"source": exc.msg or "SyntaxError"},
        ) from exc
    extracted: dict[str, ExtractedFunction] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args_str = ast.unparse(node.args)
            ret_str = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
            signature = f"{node.name}({args_str}){ret_str}"
            segment = ast.get_source_segment(source_code, node) or ast.unparse(node)
            doc = ast.get_docstring(node) or ""
            extracted[node.name] = ExtractedFunction(
                name=node.name,
                line=node.lineno,
                end_line=node.end_lineno or node.lineno,
                signature=signature,
                docstring=doc,
                code=segment,
            )
    return extracted


def normalize_experiment_config(
    raw: ExperimentConfigInput,
    *,
    available_functions: dict[str, int],
    target_count: int | None = None,
) -> NormalizedExperimentConfig:
    if (raw.dataset_id is None) != (raw.dataset_revision is None):
        raise AppError(
            ErrorCode.INPUT_INVALID,
            "Both dataset_id and dataset_revision must be provided together",
            {"dataset_id": "Pair dataset_id with dataset_revision"},
        )
    if raw.dataset_id is None and raw.selected_rows is not None:
        raise AppError(
            ErrorCode.INPUT_INVALID,
            "selected_rows requires dataset_id and dataset_revision",
            {"selected_rows": "Attach a dataset before selecting rows"},
        )

    dedup_functions: list[str] = []
    seen_fn: set[str] = set()
    for fn_raw in raw.function_names:
        fn = fn_raw.strip()
        if not fn:
            continue
        if fn not in available_functions:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                f"Function '{fn}' does not exist in selected Python source revision",
                {"function_names": f"Unknown function '{fn}'"},
            )
        if fn not in seen_fn:
            seen_fn.add(fn)
            dedup_functions.append(fn)

    if not dedup_functions:
        raise AppError(
            ErrorCode.INPUT_INVALID,
            "Select at least one target Python function",
            {"function_names": "At least one valid function is required"},
        )

    dedup_models: list[ModelTargetInput] = []
    seen_models: set[tuple[ProviderId, str]] = set()
    for target in raw.models:
        model_id = validate_model_id(target.model)
        if target.provider == ProviderId.GEMINI and ("/" in model_id or ":" in model_id):
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "Invalid Gemini model identifier",
                {"models": "Gemini model slugs cannot contain slashes or colons"},
            )
        key = (target.provider, model_id)
        if key not in seen_models:
            seen_models.add(key)
            dedup_models.append(ModelTargetInput(provider=target.provider, model=model_id))

    dedup_strategies = sorted(set(raw.strategies), key=lambda c: _STRATEGY_ORDER[c])

    dedup_rows: list[int] | None = None
    if raw.selected_rows is not None:
        dedup_rows = sorted(set(raw.selected_rows))
        if not dedup_rows or any(r <= 0 for r in dedup_rows):
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "selected_rows must contain at least one positive row number",
                {"selected_rows": "Select at least one valid CSV row"},
            )

    count = len(dedup_functions) if target_count is None else target_count
    if count > MAX_TARGET_FUNCTIONS:
        raise AppError(
            ErrorCode.INPUT_INVALID,
            "Too many distinct targets",
            {"function_names": f"Select at most {MAX_TARGET_FUNCTIONS} targets"},
        )
    run_count = count * len(dedup_models) * len(dedup_strategies) * raw.repeats
    if run_count > MAX_PLANNED_RUNS:
        raise AppError(
            ErrorCode.EXPERIMENT_RUN_LIMIT,
            f"Planned run count ({run_count}) exceeds limit of {MAX_PLANNED_RUNS}",
            {"repeats": f"Maximum {MAX_PLANNED_RUNS} planned runs per experiment"},
        )

    normalized_input = ExperimentConfigInput(
        source_id=raw.source_id,
        source_revision=raw.source_revision,
        function_names=dedup_functions,
        dataset_id=raw.dataset_id,
        dataset_revision=raw.dataset_revision,
        selected_rows=dedup_rows,
        models=dedup_models,
        strategies=dedup_strategies,
        repeats=raw.repeats,
        parameters=raw.parameters,
    )
    return NormalizedExperimentConfig(
        config=normalized_input,
        function_names=dedup_functions,
        models=dedup_models,
        strategies=dedup_strategies,
        run_count=run_count,
    )


def resolve_selected_rows(
    cfg: ExperimentConfigInput, dataset: DatasetVersion, source_sha256: str | None
) -> tuple[list[dict[str, Any]], dict[FrozenTargetKey, list[int]]]:
    selection = cfg.selected_rows if cfg.selected_rows is not None else dataset.selected_rows
    if not selection or any(type(n) is not int or n < 2 for n in selection):
        raise AppError(
            ErrorCode.INPUT_INVALID,
            "Invalid CSV selection",
            {"selected_rows": "Select at least one valid row"},
        )
    selected = sorted(set(selection))
    def index_rows(items: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
        indexed = {}
        for item in items:
            number = item.get("row_number") if isinstance(item,dict) else None
            if type(number) is not int or number in indexed:
                raise AppError(ErrorCode.INPUT_INVALID, "Inconsistent CSV row numbers",
                               {"selected_rows":"CSV row numbers must be unique integers"})
            indexed[number] = item
        return indexed

    raw = index_rows(dataset.input_rows)
    validated = index_rows(dataset.rows)
    names = {name.strip() for name in cfg.function_names}
    rows = []
    targets: dict[FrozenTargetKey, list[int]] = {}
    inspected: dict[str, set[str]] = {}
    for number in selected:
        data, result = raw.get(number), validated.get(number)
        if not data or not result or result.get("status") != "valid":
            raise AppError(
                ErrorCode.INPUT_INVALID,
                f"CSV row {number} is missing or invalid",
                {"selected_rows": f"Invalid row {number}"},
            )
        raw_name = data.get("function_name")
        name = result.get("function_name",raw_name.strip() if isinstance(raw_name,str) else None)
        if (
            not isinstance(name, str)
            or name not in names
            or not isinstance(raw_name, str)
            or name != raw_name.strip()
        ):
            raise AppError(
                ErrorCode.INPUT_INVALID,
                f"CSV row {number} does not match the selected functions",
                {"selected_rows": f"Unselected or inconsistent function at row {number}"},
            )
        row = {
            **data,
            **with_source_origin(result, dataset),
            "function_name": name,
            "python_source": data.get("python_source"),
            "dataset_id": str(dataset.dataset_id),
            "dataset_revision": dataset.revision,
        }
        if source_sha256 is None:
            try:
                if not row["has_embedded_source"] or not result.get("source_sha256"):
                    raise ValueError("Missing source digest")
                key = target_key_from_row(row)
                if key.target_source_sha256 not in inspected:
                    inspected[key.target_source_sha256] = {
                        fn.name for fn in inspect_python(row["python_source"])
                    }
                if name not in inspected[key.target_source_sha256]:
                    raise ValueError("Missing target function")
            except (ValueError, RecursionError, OverflowError) as exc:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    f"Invalid embedded Python at row {number}",
                    {"selected_rows": f"Row {number} requires verified source defining its target"},
                ) from exc
            targets.setdefault(key, []).append(number)
            row["target_source_sha256"] = key.target_source_sha256
        else:
            if result.get("source_sha256") != source_sha256:
                raise AppError(ErrorCode.INPUT_INVALID, "Dataset source digest mismatch",
                               {"selected_rows": f"Source mismatch at row {number}"})
            row["target_source_sha256"] = source_sha256
        rows.append(row)
    if names - {row["function_name"] for row in rows}:
        raise AppError(
            ErrorCode.INPUT_INVALID,
            "Selected functions have no CSV cases",
            {"function_names": "Each target must match at least one selected CSV row"},
        )
    return rows, targets
