from app.adapters.common import make_candidate
from app.services.hashing import canonicalize_url, content_hash, identity_hash, normalize_text
from app.services.validation import RawJDValidator


def candidate(**updates):
    values = dict(
        source_name="demo",
        source_type="html",
        batch_id="b1",
        adapter_version="1.0",
        source_job_id="42",
        source_url="https://example.test/jobs/42",
        raw_payload_uri="local://x",
        title=" Python  工程师 ",
        company="示例",
        location="上海",
        full_text="这是一个足够长的公开岗位描述，包含岗位的原始文字内容。",
    )
    values.update(updates)
    return make_candidate(**values)


def test_hashes_are_stable_and_normalized():
    assert normalize_text(" Ｐython\n  Engineer ") == "python engineer"
    assert identity_hash("DEMO", " 42 ") == identity_hash("demo", "42")
    assert (
        canonicalize_url("HTTPS://EXAMPLE.test/a?utm_source=x&b=2#frag")
        == "https://example.test/a?b=2"
    )
    left = {"title_raw": "A", "structured_data": {"b": 2, "a": 1}}
    right = {"structured_data": {"a": 1, "b": 2}, "title_raw": "A"}
    assert content_hash(left) == content_hash(right)


def test_validator_missing_short_and_security_signals():
    value = candidate(title=None, full_text="请登录并完成验证码")
    result = RawJDValidator().validate(value, "application/octet-stream")
    assert result.fetch_status == "failed"
    assert {
        "missing_title",
        "description_too_short",
        "possible_login_page",
        "possible_captcha_page",
        "invalid_content_type",
    }.issubset(result.fetch_warnings)


def test_validator_missing_description_and_payload():
    value = candidate(full_text=None, raw_payload_uri="")
    result = RawJDValidator().validate(value, "text/html")
    assert result.fetch_status == "partial"
    assert "description" in result.missing_fields
    assert "raw_payload_uri" in result.missing_fields
