"""Input selection, ordering and physical provenance across process boundaries."""

import json
from pathlib import Path

import pytest

from data_pipeline.config import load_config
from data_pipeline.pipeline import run_pipeline
from data_pipeline.writers import delivered_records


def process(tmp_path, files, **options):
    paths = []
    for name, rows in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [row if isinstance(row, str) else json.dumps(row, ensure_ascii=False) for row in rows]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        paths.append(str(path))
    out = tmp_path / "out"
    config = load_config(overrides={"input": paths, "output": str(out), "shard_size": 1, **options})
    result = run_pipeline(config)
    audit = (out / result["manifest"]["report"]).with_name("audit.jsonl")
    return (
        result,
        list(map(json.loads, audit.read_text(encoding="utf-8").splitlines())),
        list(delivered_records(out)),
    )


@pytest.mark.parametrize("mode,kept", [(None, []), ("substring", []), ("word", [1, 3])])
def test_keyword_boundary_policy(tmp_path, mode, kept):
    filters = {"keywords": ["违规", "bad"]}
    if mode:
        filters["keyword_mode"] = mode
    rows = [{"text": s} for s in ("这是一条含违规内容的数据", "提示：违规。", "badge", "bad case")]
    _, audit, _ = process(tmp_path, {"in.jsonl": rows}, filters=filters)
    assert [r["position"] for r in audit if r["status"] == "kept"] == kept
    assert all(r["reasons"] == ["keyword"] for r in audit if r["position"] not in kept)


@pytest.mark.parametrize("workers", [1, 2])
@pytest.mark.parametrize("backend", ["sqlite", "memory"])
def test_rejection_does_not_reserve_key_across_files_or_shards(tmp_path, workers, backend):
    files = {
        "a.jsonl": [{"id": "X", "text": "有违规内容"}, {"id": "Y", "text": "ok"}],
        "b.jsonl": [{"id": "X", "text": "first valid"}, {"id": "X", "text": "later"}],
    }
    result, audit, rows = process(
        tmp_path,
        files,
        filters={"keywords": ["违规"]},
        deduplication={"mode": "id", "backend": backend},
        workers=workers,
        batch_size=1,
    )
    assert len(result["manifest"]["shards"]) == 2
    assert [r["text"] for r in rows] == ["ok", "first valid"]
    assert [r["status"] for r in audit] == ["filtered", "kept", "kept", "exact_duplicate"]
    assert audit[-1]["representative"] == audit[2]["uid"]


def test_mixed_physical_lines_and_source_identity(tmp_path):
    files = {
        "a/x.jsonl": ["", "{bad", "  ", [], {"text": 42}, "", {"text": "valid"}],
        "b/x.jsonl": [None, "", "{bad", {"text": "another"}],
    }
    result, audit, _ = process(tmp_path, files, workers=2, batch_size=2)
    assert result["report"]["read_records"] == 7
    assert [(r["position"], r["status"]) for r in audit] == [
        (2, "parse_failed"),
        (4, "validation_failed"),
        (5, "validation_failed"),
        (7, "kept"),
        (1, "validation_failed"),
        (3, "parse_failed"),
        (4, "kept"),
    ]
    assert len({r["source"] for r in audit[:4]}) == len({r["source"] for r in audit[4:]}) == 1
    assert audit[0]["source"] != audit[4]["source"]


@pytest.mark.parametrize(
    "schema,bad,good,reason",
    [
        ("pretrain", {"text": "a", "messages": None}, {"text": "ok"}, "type:messages"),
        ("pretrain", {"text": "b", "messages": [{}]}, {"text": "ok"}, "invalid_message"),
        ("pretrain", {"text": "c", "domain": []}, {"text": "ok"}, "type:domain"),
        (
            "sft",
            {"messages": [{"role": [], "content": "a"}]},
            {"messages": [{"role": "assistant", "content": "ok"}]},
            "invalid_message",
        ),
        (
            "multimodal",
            {
                "messages": [{"role": "user", "content": "a"}],
                "resources": [{"modality": [], "path": "a.jpg"}],
            },
            {
                "messages": [{"role": "user", "content": "ok"}],
                "resources": [{"modality": "image", "path": "b.jpg"}],
            },
            "invalid_resource",
        ),
    ],
)
def test_invalid_nested_value_isolated_with_line_number(tmp_path, schema, bad, good, reason):
    _, audit, rows = process(tmp_path, {"input.jsonl": ["", bad, good]}, schema=schema)
    assert [(r["position"], r["status"]) for r in audit] == [(2, "validation_failed"), (3, "kept")]
    assert reason in audit[0]["reasons"]
    assert len(rows) == 1


def test_non_string_robot_modality_does_not_abort_batch(tmp_path):
    examples = Path(__file__).resolve().parents[1] / "examples" / "robotics.jsonl"
    sample = json.loads(examples.read_text(encoding="utf-8").splitlines()[0])
    _, audit, rows = process(
        tmp_path, {"robots.jsonl": [dict(sample, modalities=[[]]), sample]}, schema="robotics"
    )
    assert audit[0]["reasons"] == ["invalid_modalities"]
    assert audit[1]["status"] == "kept"
    assert len(rows) == 1
