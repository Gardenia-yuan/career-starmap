from celery import Celery  # type: ignore[import-untyped]

from app.core.config import get_settings

settings = get_settings()
celery_app = Celery(
    "jd_source_hub",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.workers.tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    beat_schedule={
        "schedule-due-sources-every-minute": {
            "task": "schedule_due_sources",
            "schedule": 60.0,
        },
        "publish-outbox-every-minute": {"task": "publish_outbox_events", "schedule": 60.0},
        "retry-dead-letters": {"task": "retry_dead_letters", "schedule": 600.0},
    },
)
