from __future__ import annotations

import uuid
from collections.abc import Sequence

from app.infrastructure.queue.celery_app import celery_app


def enqueue_artifact_cleanup(outbox_ids: Sequence[uuid.UUID]) -> str | None:
    """Dispatch deferred artifact cleanup task after DB commit."""
    if not outbox_ids:
        return None
    async_result = celery_app.send_task(
        "artifact.process_cleanup",
        args=[[str(oid) for oid in outbox_ids]],
        ignore_result=True,
        retry=False,
    )
    task_id = getattr(async_result, "id", None)
    return str(task_id) if task_id is not None else None
