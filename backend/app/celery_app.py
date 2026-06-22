from celery import Celery
from app.core.config import settings

celery_app = Celery(
    "stratedge",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "app.engines.backtest_tasks",
        "app.services.data_tasks",
        "app.services.report_tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,  # One task at a time per worker
    task_routes={
        "app.engines.backtest_tasks.*": {"queue": "backtest"},
        "app.services.data_tasks.*": {"queue": "data"},
        "app.services.report_tasks.*": {"queue": "reports"},
    },
    task_soft_time_limit=600,   # 10 minutes soft limit
    task_time_limit=900,         # 15 minutes hard limit
)
