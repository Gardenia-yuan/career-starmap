import io
import json
import zipfile
from itertools import islice
from pathlib import Path

import pytest
from openpyxl import Workbook

from app.adapters.file_import import FileImportAdapter
from app.domain.errors import AdapterParseError, PayloadTooLargeError


def make_xlsx() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["企业名称", "招聘岗位", "工作城市", "职位描述", "来源"])
    sheet.append(["甲公司", "AI 工程师", "上海", "研发模型", "不可信来源"])
    sheet.append(["乙公司", "IoT 工程师", "深圳", "研发设备", None])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def make_zip(members: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in members.items():
            archive.writestr(name, body)
    return output.getvalue()


def test_parse_all_rows_from_supported_formats():
    adapter = FileImportAdapter()
    csv_body = (
        "企业名称,招聘岗位,工作城市,职位描述\n甲公司,AI 工程师,上海,研发模型\n"
        "乙公司,数据工程师,北京,研发平台\n"
    ).encode()
    assert len(adapter.parse_records("jobs.csv", csv_body)) == 2
    assert len(adapter.parse_records("jobs.xlsx", make_xlsx())) == 2
    assert (
        len(
            adapter.parse_records(
                "jobs.json",
                json.dumps([{"job_title": "A"}, {"job_title": "B"}]).encode(),
            )
        )
        == 2
    )
    assert (
        len(
            adapter.parse_records(
                "jobs.jsonl",
                b'{"job_title":"A"}\n{"job_title":"B"}\n',
            )
        )
        == 2
    )


def test_zip_parses_every_allowed_member_and_rejects_unsafe_archives():
    adapter = FileImportAdapter(max_file_count=2, max_uncompressed_bytes=1024)
    body = make_zip(
        {
            "jobs.csv": b"job_title,job_description\nA,One\n",
            "nested/jobs.jsonl": b'{"job_title":"B","job_description":"Two"}\n',
        }
    )
    assert [row["job_title"] for row in adapter.parse_records("upload.zip", body)] == ["A", "B"]

    with pytest.raises(AdapterParseError):
        adapter.parse_records("upload.zip", make_zip({"../escape.csv": b"a\n1\n"}))
    with pytest.raises(AdapterParseError):
        adapter.parse_records(
            "upload.zip",
            make_zip({"a.csv": b"a\n1\n", "b.csv": b"b\n2\n", "c.csv": b"c\n3\n"}),
        )
    with pytest.raises(PayloadTooLargeError):
        FileImportAdapter(max_uncompressed_bytes=5).parse_records(
            "upload.zip", make_zip({"a.csv": b"title\nA\n"})
        )


def test_record_mapping_uses_approved_headers_but_forces_real_source():
    adapter = FileImportAdapter(source_name="local_upload")
    candidate = adapter.candidate_from_record(
        {
            "岗位关键词": "人工智能",
            "企业名称": "甲公司",
            "招聘岗位": "机器学习工程师",
            "工作城市": "上海",
            "最低月薪": 20000,
            "最高月薪": 30000,
            "职位描述": "负责模型研发",
            "招聘发布日期": "2026-08-01",
            "来源": "伪造来源",
            "unknown_column": "kept in raw",
        },
        batch_id="upload-1",
        raw_payload_uri="local://uploads/jobs.csv",
        import_name="jobs.csv",
    )

    assert candidate.business_fields.company_name == "甲公司"
    assert candidate.business_fields.job_title == "机器学习工程师"
    assert candidate.business_fields.source == "local_upload"
    assert candidate.business_fields.published_year == 2026
    assert candidate.structured_data["unknown_column"] == "kept in raw"


def test_jsonl_iteration_does_not_parse_unconsumed_rows() -> None:
    valid = [json.dumps({"job_title": f"Job {index}"}) for index in range(5)]
    body = ("\n".join([*valid, "not-json", *valid]) + "\n").encode()

    first_five = list(islice(FileImportAdapter().iter_records("jobs.jsonl", body), 5))

    assert [row_number for row_number, _ in first_five] == [1, 2, 3, 4, 5]
    assert [record["job_title"] for _, record in first_five] == [
        "Job 0",
        "Job 1",
        "Job 2",
        "Job 3",
        "Job 4",
    ]


def test_csv_path_iteration_does_not_buffer_the_whole_file(tmp_path: Path) -> None:
    path = tmp_path / "jobs.csv"
    path.write_text(
        "job_title,job_description\nA,first\nB," + ("x" * 1024 * 1024) + "\n",
        encoding="utf-8",
    )
    adapter = FileImportAdapter(max_uncompressed_bytes=32)

    first = next(adapter.iter_records_path(path.name, path))

    assert first == (2, {"job_title": "A", "job_description": "first"})


def test_csv_path_resume_skips_committed_records(tmp_path: Path) -> None:
    path = tmp_path / "jobs.csv"
    path.write_text(
        "job_title,job_description\nA,first\nB,second\nC,third\n",
        encoding="utf-8",
    )

    resumed = list(FileImportAdapter().iter_records_path(path.name, path, start_after=2))

    assert resumed == [(4, {"job_title": "C", "job_description": "third"})]
