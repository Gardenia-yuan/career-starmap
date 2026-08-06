from app.storage.base import ObjectStorage
from app.storage.factory import build_object_storage


class TaskDispatcher:
    def discover_batch(self, batch_id: str) -> str:
        from app.workers.tasks import discover_source_targets

        return str(discover_source_targets.delay(batch_id).id)

    def retry_target(self, task_id: str) -> str:
        from app.workers.tasks import fetch_and_process_target

        return str(fetch_and_process_target.delay(task_id).id)

    def import_upload(self, upload_id: str) -> str:
        from app.workers.tasks import import_upload

        return str(import_upload.delay(upload_id).id)


def get_object_storage() -> ObjectStorage:
    return build_object_storage()


def get_task_dispatcher() -> TaskDispatcher:
    return TaskDispatcher()
