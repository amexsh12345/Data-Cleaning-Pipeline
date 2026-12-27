import json
from pathlib import Path

import pytest

from data_pipeline.config import load_config
from data_pipeline.pipeline import run_pipeline
from data_pipeline.writers import delivered_records


def test_near_duplicate_pipeline_index_rebuilt_on_resume(tmp_path):
    pytest.importorskip("datasketch")
    source = tmp_path / "input.jsonl"
    text = (
        "Streaming record processing requires stable provenance, durable state and carefully defined transaction boundaries. "
        * 3
    )
    records = [
        {"id": "a", "text": text},
        {"id": "b", "text": text + " An additional annotation."},
        {"id": "c", "text": "这是一个与前文毫不相关的独立中文样本，用于防止近似去重错误删除。"},
    ]
    source.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")
    c = load_config(
        overrides={
            "input": [str(source)],
            "output": str(tmp_path / "out"),
            "batch_size": 1,
            "deduplication": {"approximate": True, "threshold": 0.7},
        }
    )
    with pytest.raises(RuntimeError):
        run_pipeline(c, fail_after_batches=1)
    result = run_pipeline(c)
    assert result["report"]["near_duplicates"] == 1
    assert [r["id"] for r in delivered_records(c["output"])] == ["a", "c"]


@pytest.mark.parametrize(
    "mode,expected", [("raw", 2), ("normalized", 1), ("id", 2), ("id_or_text", 1), ("none", 2)]
)
def test_exact_modes_are_meaningfully_distinct(tmp_path, mode, expected):
    source = tmp_path / "input.jsonl"
    source.write_text('{"id":"a","text":"Hello world"}\n{"id":"b","text":" HELLO   world "}\n')
    c = load_config(
        overrides={"input": [str(source)], "output": str(tmp_path / "out"), "deduplication": {"mode": mode}}
    )
    assert run_pipeline(c)["report"]["kept_records"] == expected


def test_model_quality_hooks_filter_and_report_without_network(tmp_path, monkeypatch):
    import data_pipeline.models as module

    class PPL:
        def __init__(self, *args, **kwargs):
            pass

        def score(self, texts):
            return [
                {
                    "ppl": 50 if "bad" in t else 2,
                    "scored_tokens": 3,
                    "negative_log_likelihood": 2.0,
                    "reason": "ok",
                }
                for t in texts
            ]

    class Classifier:
        def __init__(self, *args, **kwargs):
            pass

        def score(self, texts):
            return [0.1 if "classifier" in t else 0.9 for t in texts]

    monkeypatch.setattr(module, "PerplexityScorer", PPL)
    monkeypatch.setattr(module, "ClassifierScorer", Classifier)
    source = tmp_path / "input.jsonl"
    source.write_text(
        '{"text":"good material"}\n{"text":"bad material"}\n{"text":"classifier rejects this"}\n'
    )
    c = load_config(
        overrides={
            "input": [str(source)],
            "output": str(tmp_path / "out"),
            "quality": {
                "ppl_model": "injected",
                "max_ppl": 10,
                "classifier_model": "injected",
                "min_classifier": 0.5,
            },
        }
    )
    report = run_pipeline(c)["report"]
    assert report["kept_records"] == 1
    assert report["filter_reason_hits"]["ppl_threshold"] == 1
    assert report["filter_reason_hits"]["classifier_threshold"] == 1
    assert report["model_metric_means_kept"]["ppl"] == 2


def test_sources_optional_payload_and_stratified_review_are_traceable(tmp_path):
    source = tmp_path / "input.jsonl"
    records = [{"id": str(i), "text": "blocked example " + str(i)} for i in range(20)]
    source.write_text("\n".join(json.dumps(r) for r in records))
    c = load_config(
        overrides={
            "input": [str(source)],
            "output": str(tmp_path / "out"),
            "filters": {"keywords": ["blocked"], "keyword_action": "quarantine"},
            "reporting": {"include_rejected_payload": True, "review_per_stratum": 3},
        }
    )
    result = run_pipeline(c)
    directory = Path(c["output"]) / Path(result["manifest"]["report"]).parent
    rejected = [json.loads(line) for line in (directory / "rejected.jsonl").read_text().splitlines()]
    assert len(rejected) == 20 and rejected[0]["record"]["text"].startswith("blocked")
    assert all(r["_pipeline"]["raw_hash"] for r in rejected)
    assert len((directory / "review.jsonl").read_text().splitlines()) == 3
