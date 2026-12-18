from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.core.srs_contracts import PromptOrigin
from app.modules.prompts.models import PromptStatus, StrategyCode
from app.modules.prompts.protocol import (
    TBD04_OFFICIAL_TEMPLATES_APPROVED,
    validate_output_schema,
    validate_schema_version,
)


class PromptTemplateSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    strategy: StrategyCode
    title: str
    current_version: int
    approved_version: int | None
    status: PromptStatus
    updated_at: datetime


class _UserProtocolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    origin: Literal[PromptOrigin.USER_CUSTOM] = PromptOrigin.USER_CUSTOM
    output_schema: Annotated[dict[str, Any], AfterValidator(validate_output_schema)] | None = None
    schema_version: Annotated[str, AfterValidator(validate_schema_version)] | None = None


class PromptVersionInput(_UserProtocolInput):
    system_template: str | None = Field(default=None, max_length=16000)
    user_template: str = Field(min_length=1, max_length=32000)
    notes: str | None = Field(default=None, max_length=2000)


class PromptVersionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: uuid.UUID
    template_id: uuid.UUID
    origin: PromptOrigin | None = None
    output_schema: dict[str, Any] | None = None
    schema_version: str | None = None
    tbd04_official_approved: Literal[False] = TBD04_OFFICIAL_TEMPLATES_APPROVED
    strategy: StrategyCode
    version: int
    status: PromptStatus
    system_template: str | None
    user_template: str
    required_variables: list[str]
    sha256: str
    notes: str | None
    approved_at: datetime | None
    created_at: datetime


class PromptRenderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    context: dict[str, str]


class PromptRenderOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    strategy: StrategyCode
    version: int
    template_sha256: str
    rendered_system: str | None
    rendered_user: str
    rendered_sha256: str


class PromptReadinessOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    project_id: uuid.UUID
    all_approved: bool
    tbd04_official_approved: Literal[False] = TBD04_OFFICIAL_TEMPLATES_APPROVED
    approved_strategies: list[StrategyCode]
    missing_strategies: list[StrategyCode]


class PromptBundleStrategyInput(_UserProtocolInput):
    strategy: StrategyCode
    system_template: str | None = Field(default=None, max_length=16000)
    user_template: str = Field(min_length=1, max_length=32000)
    review_notes: str = Field(min_length=1, max_length=2000)
    placeholder_verified: Literal[True]


class PromptBundleFinalizeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategies: list[PromptBundleStrategyInput]


class PromptBundleFinalizeOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    project_id: uuid.UUID
    bundle_sha256: str
    versions: list[PromptVersionOutput]
