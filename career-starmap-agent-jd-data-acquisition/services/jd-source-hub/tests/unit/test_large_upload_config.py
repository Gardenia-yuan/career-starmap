import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_large_upload_defaults_are_bounded() -> None:
    settings = Settings(_env_file=None)

    assert settings.upload_max_bytes == 524_288_000
    assert settings.upload_buffered_max_bytes == 26_214_400
    assert settings.upload_stream_chunk_bytes == 8_388_608
    assert settings.upload_stream_chunk_bytes <= settings.upload_max_bytes


def test_stream_chunk_cannot_exceed_large_upload_limit() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            upload_max_bytes=1024,
            upload_stream_chunk_bytes=2048,
        )
