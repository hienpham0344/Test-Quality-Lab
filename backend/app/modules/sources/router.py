import uuid
from datetime import datetime
from email.message import Message

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.orm import Session

from app.core.exceptions import AppError, ErrorCode
from app.core.srs_contracts import SourceOrigin
from app.infrastructure.database.session import get_db
from app.modules.auth.dependencies import current_user
from app.modules.auth.models import User
from app.modules.sources.service import MAX_SOURCE_BYTES, SourceService

router = APIRouter(prefix="/projects/{project_id}/sources", tags=["sources"])


class SourceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str


class SourceOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    current_revision: int
    created_at: datetime
    updated_at: datetime


class FunctionOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    line: int
    signature: str


class VersionOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source_id: uuid.UUID
    revision: int
    sha256: str
    byte_size: int
    origin: str
    created_at: datetime
    functions: list[FunctionOutput]


class VersionWithCode(VersionOutput):
    code: str


def _upload_error(status: int, message: str) -> HTTPException:
    return HTTPException(status, detail={
        "code": ErrorCode.INPUT_INVALID, "message": message, "fields": {"code": message},
    })


def _validate_filenames(request: Request) -> None:
    filenames = request.headers.getlist("x-filename")
    for value in request.headers.getlist("content-disposition"):
        disposition = Message()
        disposition["Content-Disposition"] = value
        filename = disposition.get_filename()
        if filename is not None:
            filenames.append(filename)
    if any(not name.lower().endswith(".py") for name in filenames):
        message = "Python filenames must end in .py"
        raise AppError(ErrorCode.INPUT_INVALID, message, {"filename": message})


async def _source_bytes(request: Request) -> tuple[bytes, SourceOrigin]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in {"application/json", "text/x-python", "application/octet-stream"}:
        raise _upload_error(415, "Use JSON or raw Python file bytes")
    if content_type != "application/json":
        _validate_filenames(request)
    limit = MAX_SOURCE_BYTES * 2 + 1024 if content_type == "application/json" else MAX_SOURCE_BYTES
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise _upload_error(413, "Source exceeds size limit")
        body.extend(chunk)
    if content_type != "application/json":
        return bytes(body), SourceOrigin.FILE
    try:
        payload = SourceInput.model_validate_json(body)
    except ValidationError as exc:
        message = "Expected JSON object with only a code string"
        raise AppError(ErrorCode.INPUT_INVALID, message, {"code": message}) from exc
    return payload.code.encode("utf-8"), SourceOrigin.PASTE


@router.post("", status_code=201, response_model=VersionOutput)
async def create_source(
    project_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    data, origin = await _source_bytes(request)
    version = SourceService(db).create(user.id, project_id, data, origin=origin)
    if version is None:
        raise AppError(ErrorCode.NOT_FOUND, "Project not found")
    return version


@router.get("", response_model=list[SourceOutput])
def list_sources(
    project_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    sources = SourceService(db).list_owned(user.id, project_id)
    if sources is None:
        raise AppError(ErrorCode.NOT_FOUND, "Project not found")
    return sources


@router.post("/{source_id}/versions", status_code=201, response_model=VersionOutput)
async def add_version(
    project_id: uuid.UUID,
    source_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    data, origin = await _source_bytes(request)
    version = SourceService(db).add_version(user.id, project_id, source_id, data, origin=origin)
    if version is None:
        raise AppError(ErrorCode.NOT_FOUND, "Source not found")
    return version


@router.get("/{source_id}/versions", response_model=list[VersionOutput])
def list_versions(
    project_id: uuid.UUID,
    source_id: uuid.UUID,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    versions = SourceService(db).list_versions(user.id, project_id, source_id)
    if versions is None:
        raise AppError(ErrorCode.NOT_FOUND, "Source not found")
    return versions


@router.get("/{source_id}/versions/{revision}", response_model=VersionWithCode)
def get_version(
    project_id: uuid.UUID,
    source_id: uuid.UUID,
    revision: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    version = SourceService(db).get(user.id, project_id, source_id, revision)
    if version is None:
        raise AppError(ErrorCode.NOT_FOUND, "Source version not found")
    return version
