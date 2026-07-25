import boto3  # type: ignore[import-untyped]

from app.core.config import Settings, get_settings
from app.storage.base import ObjectStorage
from app.storage.local import LocalObjectStorage
from app.storage.minio import MinIOObjectStorage


def build_object_storage(settings: Settings | None = None) -> ObjectStorage:
    settings = settings or get_settings()
    if settings.object_storage_backend.lower() == "minio":
        scheme = "https" if settings.minio_secure else "http"
        client = boto3.client(
            "s3",
            endpoint_url=f"{scheme}://{settings.minio_endpoint}",
            aws_access_key_id=settings.minio_access_key.get_secret_value(),
            aws_secret_access_key=settings.minio_secret_key.get_secret_value(),
        )
        return MinIOObjectStorage(client, settings.minio_bucket)
    return LocalObjectStorage(settings.local_storage_path)
