import io
import json

import pytest

from app.storage.local import LocalObjectStorage
from app.storage.minio import MinIOObjectStorage


class BoundedReader(io.BytesIO):
    def __init__(self, value: bytes) -> None:
        super().__init__(value)
        self.read_sizes: list[int] = []

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            raise AssertionError("unbounded read is forbidden")
        self.read_sizes.append(size)
        return super().read(size)


@pytest.mark.asyncio
async def test_local_storage_streams_file_without_unbounded_read(tmp_path) -> None:
    source = BoundedReader(b"abcdef")
    storage = LocalObjectStorage(tmp_path / "objects")

    uri = await storage.put_fileobj("raw/jobs.csv", source, "text/csv", "known-digest")
    destination = tmp_path / "copy.csv"
    await storage.download_to_path(uri, destination, chunk_size=2)

    assert destination.read_bytes() == b"abcdef"
    assert source.read_sizes and all(size > 0 for size in source.read_sizes)
    metadata = json.loads((tmp_path / "objects/raw/jobs.csv.metadata.json").read_text())
    assert metadata["sha256"] == "known-digest"


class StreamingS3Client:
    def __init__(self) -> None:
        self.upload: dict[str, object] = {}
        self.download_body = BoundedReader(b"streamed")

    def upload_fileobj(self, fileobj, bucket, key, ExtraArgs, Config) -> None:
        chunks: list[bytes] = []
        while chunk := fileobj.read(2):
            chunks.append(chunk)
        self.upload = {
            "bucket": bucket,
            "key": key,
            "extra": ExtraArgs,
            "config": Config,
            "body": b"".join(chunks),
        }

    def get_object(self, **kwargs):
        return {"Body": self.download_body}


@pytest.mark.asyncio
async def test_minio_uses_bounded_single_concurrency_transfers(tmp_path) -> None:
    client = StreamingS3Client()
    storage = MinIOObjectStorage(client, "bucket", transfer_chunk_size=8 * 1024 * 1024)

    uri = await storage.put_fileobj(
        "raw/jobs.csv", BoundedReader(b"streamed"), "text/csv", "known-digest"
    )
    destination = tmp_path / "jobs.csv"
    await storage.download_to_path(uri, destination, chunk_size=3)

    assert client.upload["body"] == b"streamed"
    assert client.upload["extra"] == {
        "ContentType": "text/csv",
        "Metadata": {"sha256": "known-digest"},
    }
    config = client.upload["config"]
    assert config.multipart_chunksize == 8 * 1024 * 1024
    assert config.max_concurrency == 1
    assert config.use_threads is False
    assert destination.read_bytes() == b"streamed"
    assert client.download_body.read_sizes == [3, 3, 3, 3]
