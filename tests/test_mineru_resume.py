"""Contract tests for the optional MinerU document parsing boundary."""

from __future__ import annotations

import io
import json
import os
import unittest
import zipfile
from unittest.mock import Mock, patch
from xml.sax.saxutils import escape

import httpx
from pypdf import PdfWriter

from src.platform.service import PlatformService
from src.resume.extractors import MinerUDocumentExtractor
from src.resume.parser import ResumeParseError, ResumeParser, ResumeServiceUnavailable


def _blank_pdf_bytes() -> bytes:
    buffer = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.write(buffer)
    return buffer.getvalue()


def _docx_bytes(paragraphs: list[str]) -> bytes:
    body = "".join(
        f"<w:p><w:r><w:t>{escape(paragraph)}</w:t></w:r></w:p>"
        for paragraph in paragraphs
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/'
        f'wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document)
    return buffer.getvalue()


class MinerUResumeExtractionTests(unittest.TestCase):
    def test_mineru_handles_pdf_without_embedded_text(self) -> None:
        captured_body = b""
        captured_path = ""

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal captured_body, captured_path
            captured_body = request.read()
            captured_path = request.url.path
            return httpx.Response(
                200,
                json={
                    "version": "3.4.4",
                    "results": {
                        "resume": {
                            "md_content": (
                                "# 个人简历\n硕士，4年人工智能应用开发经验。\n"
                                "熟练掌握 Python，熟悉 Docker。邮箱 mineru@example.com。"
                            )
                        }
                    },
                },
            )

        extractor = MinerUDocumentExtractor(
            "http://mineru-api:8000",
            transport=httpx.MockTransport(handler),
        )
        parser = ResumeParser(document_extractor=extractor)
        with patch("httpx.Client", wraps=httpx.Client) as client_factory:
            profile = parser.parse_bytes(
                _blank_pdf_bytes(),
                filename="张三-candidate.pdf",
            )
        serialized = json.dumps(profile.to_dict(), ensure_ascii=False)

        self.assertEqual(profile.document_parser, "mineru")
        self.assertEqual(profile.document_parser_version, "3.4.4")
        self.assertEqual(profile.document_parser_status, "enhanced")
        self.assertEqual(profile.education_level, "硕士")
        self.assertEqual(profile.experience_years, 4.0)
        self.assertEqual({item.name for item in profile.skills}, {"Python", "Docker"})
        self.assertNotIn("mineru@example.com", serialized)
        self.assertEqual(captured_path, "/file_parse")
        self.assertIn(b'filename="resume.pdf"', captured_body)
        self.assertNotIn("张三".encode(), captured_body)
        self.assertIn(
            b'name="return_original_file"\r\n\r\nfalse',
            captured_body,
        )
        self.assertFalse(client_factory.call_args.kwargs["trust_env"])

        broken_page = Mock()
        broken_page.extract_text.side_effect = RuntimeError("pypdf text failure")
        broken_reader = Mock(is_encrypted=False, pages=[broken_page])
        with patch("pypdf.PdfReader", return_value=broken_reader):
            recovered = parser.parse_bytes(b"%PDF-complex", filename="complex.pdf")
        self.assertEqual(recovered.document_parser_status, "enhanced")
        with (
            patch("pypdf.PdfReader", return_value=broken_reader),
            self.assertRaisesRegex(ResumeParseError, "PDF正文无法提取"),
        ):
            ResumeParser().parse_bytes(b"%PDF-complex", filename="complex.pdf")

    def test_content_list_is_supported_when_markdown_is_absent(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "results": {
                        "resume": {
                            "content_list": json.dumps(
                                [
                                    {"type": "title", "text": "简历"},
                                    {
                                        "type": "text",
                                        "text": "本科，3年开发经验。",
                                    },
                                    {
                                        "type": "table",
                                        "table_body": "<table><td>Python</td></table>",
                                    },
                                ],
                                ensure_ascii=False,
                            )
                        }
                    }
                },
            )

        parser = ResumeParser(
            document_extractor=MinerUDocumentExtractor(
                "http://127.0.0.1:8000",
                transport=httpx.MockTransport(handler),
            )
        )
        profile = parser.parse_bytes(
            _docx_bytes(["占位内容"]),
            filename="resume.docx",
        )

        self.assertEqual(profile.document_parser, "mineru")
        self.assertEqual(profile.document_parser_status, "enhanced")
        self.assertEqual(profile.education_level, "本科")
        self.assertEqual(profile.experience_years, 3.0)
        self.assertIn("Python", {item.name for item in profile.skills})

    def test_mineru_failure_falls_back_without_exposing_service_details(self) -> None:
        responses = (
            lambda: httpx.Response(503, text="internal model path /secret/model"),
            lambda: httpx.Response(
                200,
                json={"results": {"resume": {"md_content": "x"}}},
            ),
            lambda: httpx.Response(
                200,
                json={"results": {"resume": {"md_content": "x" * 200_001}}},
            ),
        )
        for response_factory in responses:
            with self.subTest(response=response_factory):
                parser = ResumeParser(
                    document_extractor=MinerUDocumentExtractor(
                        "http://mineru-api:8000",
                        transport=httpx.MockTransport(
                            lambda _, factory=response_factory: factory()
                        ),
                    )
                )
                profile = parser.parse_bytes(
                    _docx_bytes(["本科，2年Python开发经验。"]),
                    filename="resume.docx",
                )

                self.assertEqual(profile.document_parser, "builtin")
                self.assertEqual(profile.document_parser_status, "fallback")
                self.assertIn("增强解析不可用，已回退到内置解析器", profile.warnings)
                self.assertNotIn(
                    "secret", json.dumps(profile.to_dict(), ensure_ascii=False)
                )

    def test_required_mineru_failure_returns_safe_resume_error(self) -> None:
        parser = ResumeParser(
            document_extractor=MinerUDocumentExtractor(
                "http://mineru-api:8000",
                transport=httpx.MockTransport(
                    lambda _: httpx.Response(500, text="private traceback")
                ),
            ),
            document_extractor_required=True,
        )

        with self.assertRaisesRegex(ResumeServiceUnavailable, "增强文档解析服务不可用"):
            parser.parse_bytes(
                _docx_bytes(["本科，2年Python开发经验。"]),
                filename="resume.docx",
            )

    def test_public_mineru_url_requires_explicit_privacy_override(self) -> None:
        with self.assertRaisesRegex(ValueError, "public MinerU hosts are blocked"):
            MinerUDocumentExtractor("https://parser.example.com")
        with self.assertRaisesRegex(ValueError, "public MinerU hosts are blocked"):
            MinerUDocumentExtractor("http://169.254.169.254/latest/meta-data")
        with self.assertRaisesRegex(ValueError, "public MinerU hosts are blocked"):
            MinerUDocumentExtractor("http://unreviewed.local:8000")
        with self.assertRaisesRegex(ValueError, "invalid port"):
            MinerUDocumentExtractor("http://localhost:not-a-port")
        with self.assertRaisesRegex(ValueError, "invalid port"):
            MinerUDocumentExtractor("http://localhost:0")
        with self.assertRaisesRegex(ValueError, "between 0 and 3600"):
            MinerUDocumentExtractor(
                "http://localhost:8000", timeout_seconds=float("nan")
            )
        with self.assertRaisesRegex(ValueError, "must use https"):
            MinerUDocumentExtractor(
                "http://parser.example.com",
                allow_remote=True,
            )

        extractor = MinerUDocumentExtractor(
            "https://parser.example.com",
            allow_remote=True,
            transport=httpx.MockTransport(lambda _: httpx.Response(500)),
        )
        self.assertEqual(extractor.base_url, "https://parser.example.com")

        with patch.dict(
            os.environ,
            {
                "CAREER_MINERU_API_URL": "http://localhost:8000",
                "CAREER_MINERU_BACKEND": "pipeline",
                "CAREER_MINERU_EFFORT": "medium",
                "CAREER_MINERU_TIMEOUT_SECONDS": "120",
                "CAREER_MINERU_REQUIRED": "false",
                "CAREER_MINERU_ALLOW_REMOTE": "false",
            },
        ):
            configured_health = PlatformService().health()
        self.assertEqual(configured_health["resume_document_parser"], "mineru")
        self.assertIsNone(configured_health["resume_document_parser_ready"])

        with (
            patch.dict(
                os.environ,
                {
                    "CAREER_MINERU_API_URL": "",
                    "CAREER_MINERU_REQUIRED": "true",
                },
            ),
            self.assertRaisesRegex(ValueError, "requires CAREER_MINERU_API_URL"),
        ):
            PlatformService()


if __name__ == "__main__":
    unittest.main()
