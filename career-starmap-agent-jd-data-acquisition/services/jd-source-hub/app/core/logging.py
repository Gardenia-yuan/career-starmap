import json
import logging
import re
from typing import Any

SENSITIVE_KEYS = {
    "api_key",
    "authorization",
    "cookie",
    "token",
    "password",
    "secret",
    "storage_state",
}

SENSITIVE_QUERY_VALUE = re.compile(
    r"(?i)([?&](?:api[_-]?key|access[_-]?token|token|secret|password)=)([^&\s\"']+)"
)


def redact_message(message: str) -> str:
    return SENSITIVE_QUERY_VALUE.sub(r"\1[REDACTED]", message)


def suppress_sensitive_url_loggers() -> None:
    # httpx/httpcore INFO messages include the final URL, including query credentials.
    for logger_name in ("httpx", "httpcore"):
        logging.getLogger(logger_name).setLevel(logging.WARNING)


def sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if key.lower() in SENSITIVE_KEYS else sanitize(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "level": record.levelname,
            "logger": record.name,
            "message": redact_message(record.getMessage()),
        }
        context = getattr(record, "context", None)
        if context:
            payload.update(sanitize(context))
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    suppress_sensitive_url_loggers()
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level.upper(), handlers=[handler], force=True)
