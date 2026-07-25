import asyncio
from typing import Any

from app.domain.errors import ObjectStorageError
from app.storage.base import ObjectStorage


class MinIOObjectStorage(ObjectStorage):
    def __init__(self, client: Any, bucket: str) -> None:
        self.client, self.bucket = client, bucket

    async def put_bytes(self, key: str, content: bytes, content_type: str) -> str:
        try:
            await asyncio.to_thread(
                self.client.put_object,
                Bucket=self.bucket,
                Key=key,
                Body=content,
                ContentType=content_type,
                Metadata={"sha256": __import__("hashlib").sha256(content).hexdigest()},
            )
        except Exception as exc:
            raise ObjectStorageError("S3 put_object failed") from exc
        return f"s3://{self.bucket}/{key}"

    async def get_bytes(self, uri: str) -> bytes:
        prefix = f"s3://{self.bucket}/"
        if not uri.startswith(prefix) or ".." in uri.removeprefix(prefix).split("/"):
            raise ObjectStorageError("unsafe or foreign S3 URI")
        try:
            response = await asyncio.to_thread(
                self.client.get_object, Bucket=self.bucket, Key=uri.removeprefix(prefix)
            )
            return await asyncio.to_thread(response["Body"].read)
        except Exception as exc:
            raise ObjectStorageError("S3 get_object failed") from exc
