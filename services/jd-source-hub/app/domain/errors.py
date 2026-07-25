class AcquisitionError(Exception):
    code = "acquisition_error"
    retryable = False


class NetworkFetchError(AcquisitionError):
    code, retryable = "network_fetch_error", True


class RateLimitedError(AcquisitionError):
    code, retryable = "rate_limited", True

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class AuthenticationRequiredError(AcquisitionError):
    code = "authentication_required"


class AccessDeniedError(AcquisitionError):
    code = "access_denied"


class CaptchaDetectedError(AcquisitionError):
    code = "captcha_detected"


class PayloadTooLargeError(AcquisitionError):
    code = "payload_too_large"


class UnsupportedContentTypeError(AcquisitionError):
    code = "unsupported_content_type"


class AdapterParseError(AcquisitionError):
    code = "adapter_parse_error"


class ObjectStorageError(AcquisitionError):
    code = "object_storage_error"


class SourceAlreadyRunningError(AcquisitionError):
    code = "source_already_running"


class SourceDisabledError(AcquisitionError):
    code = "source_disabled"
