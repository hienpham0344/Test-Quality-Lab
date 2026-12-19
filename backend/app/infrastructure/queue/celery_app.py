from celery import Celery  # type: ignore[import-untyped]
from celery.schedules import crontab  # type: ignore[import-untyped]

from app.core.config import get_settings
from app.core.logging import install_log_redaction

install_log_redaction()
settings = get_settings()
celery_app = Celery("test_quality_lab", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(task_serializer="json", accept_content=["json"], result_serializer="json")
celery_app.conf.beat_schedule = {
    "auth-cleanup-expired": {"task": "auth.cleanup_expired", "schedule": crontab(hour=3, minute=0)},
    "audit-run-retention": {"task": "audit.run_retention", "schedule": crontab(hour=3, minute=30)},
    "execution-recover-stale": {"task": "execution.recover_stale", "schedule": crontab(minute="*/5")},
    "artifact-sweep-cleanup": {"task": "artifact.sweep_cleanup", "schedule": crontab(minute="*/2")},
}
celery_app.autodiscover_tasks(["app.jobs"])
