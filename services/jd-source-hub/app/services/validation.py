from app.domain.raw_jd import RawJDCandidate


class RawJDValidator:
    def __init__(self, min_text_length: int = 30) -> None:
        self.min_text_length = min_text_length

    def validate(
        self, candidate: RawJDCandidate, content_type: str | None = None
    ) -> RawJDCandidate:
        missing: list[str] = []
        warnings = list(candidate.fetch_warnings)
        text = candidate.full_text or ""
        lowered = text.lower()
        if not candidate.title_raw:
            missing.append("title_raw")
            warnings.append("missing_title")
        if not text and not candidate.structured_data:
            missing.append("description")
            warnings.append("missing_description")
        elif text and len(text.strip()) < self.min_text_length:
            warnings.append("description_too_short")
        signals = {
            "possible_login_page": ("登录", "sign in", "login"),
            "possible_captcha_page": ("验证码", "captcha", "人机验证"),
            "possible_access_denied": ("access denied", "访问被拒绝", "forbidden"),
        }
        for warning, tokens in signals.items():
            if any(token in lowered for token in tokens):
                warnings.append(warning)
        if content_type and not any(
            kind in content_type.lower() for kind in ("json", "html", "text", "xml", "pdf", "csv")
        ):
            warnings.append("invalid_content_type")
        if not candidate.raw_payload_uri:
            missing.append("raw_payload_uri")
            warnings.append("raw_payload_missing")
        severe = {"possible_login_page", "possible_captcha_page", "possible_access_denied"}
        status = (
            "failed" if severe.intersection(warnings) else ("partial" if warnings else "success")
        )
        return candidate.model_copy(
            update={
                "missing_fields": sorted(set(missing)),
                "fetch_warnings": sorted(set(warnings)),
                "fetch_status": status,
            }
        )
