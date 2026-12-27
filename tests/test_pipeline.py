import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml


@pytest.mark.parametrize(
    "match_mode,expected_ids,expected_rejections",
    [
        (
            "substring",
            ["001", "004"],
            [
                {"id": "002", "matched_words": ["bad", "spam"]},
                {"id": "003", "matched_words": ["bad"]},
            ],
        ),
        (
            "word",
            ["001", "003", "004"],
            [{"id": "002", "matched_words": ["bad", "spam"]}],
        ),
    ],
)
def test_pipeline_filters_keywords_without_inflating_duplicate_counts(
    tmp_path, match_mode, expected_ids, expected_rejections
):
    input_path = tmp_path / "input.jsonl"
    keyword_path = tmp_path / "bad_words.txt"
    config_path = tmp_path / "config.yaml"
    output_path = tmp_path / "clean.jsonl"
    report_path = tmp_path / "report.json"

    records = [
        {"id": "001", "text": "hello"},
        {"id": "001", "text": "hello"},
        {"id": "002", "text": "BAD spam"},
        {"id": "003", "text": "a badger"},
        {"id": "004", "text": "fine"},
        {"id": "005"},
    ]
    input_path.write_text(
        "".join(json.dumps(record) + "\n" for record in records) + "{broken\n",
        encoding="utf-8",
    )
    keyword_path.write_text("# example keywords\nbad\nspam\n", encoding="utf-8")
    config = {
        "cleaning": {
            "min_length": 1,
            "max_length": 2048,
            "strip_text": True,
            "collapse_whitespace": True,
            "bad_words_path": str(keyword_path),
            "match_mode": match_mode,
        },
        "logging": {"level": "INFO", "log_path": str(tmp_path / "pipeline.log")},
    }
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

    project_root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [
            sys.executable,
            "-X", "utf8",
            str(project_root / "main.py"),
            "--input", str(input_path),
            "--config", str(config_path),
            "--output", str(output_path),
            "--report", str(report_path),
        ],
        cwd=project_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    cleaned_records = [
        json.loads(line) for line in output_path.read_text(encoding="utf-8").splitlines()
    ]
    report = json.loads(report_path.read_text(encoding="utf-8"))

    assert [record["id"] for record in cleaned_records] == expected_ids
    assert report["match_mode"] == match_mode
    assert report["parsed_record_count"] == 6
    assert report["parse_error_count"] == 1
    assert report["validation_error_count"] == 1
    assert report["valid_record_count"] == 5
    assert report["duplicate_record_count"] == 1
    assert report["duplicate_deletion_counts"] == {
        "id_only": 0, "text_only": 0, "both": 1
    }
    assert report["bad_word_record_count"] == len(expected_rejections)
    assert report["bad_word_rejections"] == expected_rejections
    assert report["final_record_count"] == len(expected_ids)
    assert report["profile"]["record_count"] == len(expected_ids)
    assert report["parsed_record_count"] == (
        report["validation_error_count"]
        + report["duplicate_record_count"]
        + report["bad_word_record_count"]
        + report["final_record_count"]
    )
