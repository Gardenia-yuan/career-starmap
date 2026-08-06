import asyncio
from pathlib import Path
from typing import Any, BinaryIO

from boto3.s3.transfer import TransferConfig  # type: ignore[import-untyped]

from app.domain.errors import ObjectStorageError
from app.storage.base import ObjectStorage


class MinIOObjectStorage(ObjectStorage):
    def __init__(
        self, client: Any, bucket: str, transfer_chunk_size: int = 8 * 1024 * 1024
    ) -> None:
        self.client, self.bucket = client, bucket
        self.transfer_chunk_size = transfer_chunk_size

    def _key_from_uri(self, uri: str) -> str:
        prefix = f"s3://{self.bucket}/"
        key = uri.removeprefix(prefix)
        if not uri.startswith(prefix) or ".." in key.split("/"):
            raise ObjectStorageError("unsafe or foreign S3 URI")
        return key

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
        key = self._key_from_uri(uri)
        try:
            response = await asyncio.to_thread(
                self.client.get_object, Bucket=self.bucket, Key=key
            )
            return await asyncio.to_thread(response["Body"].read)
        except Exception as exc:
            raise ObjectStorageError("S3 get_object failed") from exc

    async def put_fileobj(
        self,
        key: str,
        fileobj: BinaryIO,
        content_type: str,
        sha256: str,
    ) -> str:
        config = TransferConfig(
            multipart_threshold=self.transfer_chunk_size,
            multipart_chunksize=self.transfer_chunk_size,
            max_concurrency=1,
            use_threads=False,
        )
        try:
            await asyncio.to_thread(
                self.client.upload_fileobj,
                fileobj,
                self.bucket,
                key,
                ExtraArgs={"ContentType": content_type, "Metadata": {"sha256": sha256}},
                Config=config,
            )
        except Exception as exc:
            raise ObjectStorageError("S3 upload_fileobj failed") from exc
        return f"s3://{self.bucket}/{key}"

    async def download_to_path(self, uri: str, destination: Path, chunk_size: int) -> None:
        key = self._key_from_uri(uri)

        def download() -> None:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
            body = response["Body"]
            try:
                destination.parent.mkdir(parents=True, exist_ok=True)
                with destination.open("wb") as output:
                    while chunk := body.read(chunk_size):
                        output.write(chunk)
            finally:
                close = getattr(body, "close", None)
                if close is not None:
                    close()

        try:
            await asyncio.to_thread(download)
        except Exception as exc:
            raise ObjectStorageError("S3 download failed") from exc
