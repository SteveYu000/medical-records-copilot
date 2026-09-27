from celery import Celery

from .config import get_settings
from .db import SessionLocal
from .models import TaskRecord
from .services import execute_task

settings = get_settings()
celery_app = Celery("clinic", broker=settings.celery_broker_url)
celery_app.conf.task_serializer = "json"
celery_app.conf.accept_content = ["json"]


@celery_app.task(name="clinic.execute_task")
def run_task(task_id: str):
    with SessionLocal() as db:
        task = db.get(TaskRecord, task_id)
        if task is not None and task.status == "queued":
            execute_task(db, task, settings)
