"""Integration tests for real data loss, corruption and resume failure modes."""

import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from data_pipeline.config import load_config, validate
from data_pipeline.pipeline import run_pipeline
from data_pipeline.readers import discover, read_records
from data_pipeline.writers import delivered_records


@pytest.fixture
def setup_run(tmp_path):
    def setup(records=None, **updates):
        path = tmp_path / "input.jsonl"
        if records is not None:
            path.write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
            )
        elif not path.exists():
            path.write_text("", encoding="utf-8")
        c = load_config(
            overrides={
                "input": [str(path)],
                "output": str(tmp_path / "output"),
                "batch_size": 2,
                "shard_size": 2,
            }
        )
        for key, value in updates.items():
            if isinstance(c[key], dict):
                c[key].update(value)
            else:
                c[key] = value
        return c

    return setup


def clean_records(c):
    return [{k: v for k, v in r.items() if k != "_pipeline"} for r in delivered_records(c["output"])]


def test_counts_reconcile_with_actual_files(setup_run):
    c = setup_run(
        [
            {"id": "1", "text": "hello world"},
            {"id": "2", "text": " HELLO   world "},
            {"id": "3", "text": 3},
            {"id": "4", "text": "banned material"},
        ],
        filters={"keywords": ["banned"]},
    )
    with Path(c["input"][0]).open("ab") as handle:
        handle.write(b"\n{bad\n\xff\n")
    result = run_pipeline(c)
    report = result["report"]
    assert report["read_records"] == 6
    assert report["parse_failures"] == 2
    assert report["validation_failures"] == 1
    assert report["exact_duplicates"] == 1
    assert report["status_counts"]["filtered"] == 1
    assert report["kept_records"] == len(clean_records(c)) == 1
    assert report["conservation"]["balanced"]
    directory = Path(c["output"]) / Path(result["manifest"]["report"]).parent
    assert {p.name for p in directory.glob("report.*")} == {
        "report.json",
        "report.csv",
        "report.md",
        "report.html",
    }
    assert "banned material" not in (directory / "rejected.jsonl").read_text(encoding="utf-8")


def test_resume_after_committed_batch_has_no_missing_or_duplicate_rows(setup_run):
    records = [{"id": str(i), "text": f"unique text number {i}"} for i in range(7)]
    c = setup_run(records)
    with pytest.raises(RuntimeError, match="interruption"):
        run_pipeline(c, fail_after_batches=2)
    assert not (Path(c["output"]) / "manifest.json").exists()
    assert run_pipeline(c)["report"]["read_records"] == 7
    assert clean_records(c) == records
    run_pipeline(c)
    assert clean_records(c) == records


def test_failed_publication_preserves_previous_snapshot(setup_run):
    c = setup_run([{"id": "a", "text": "alpha"}])
    first = run_pipeline(c)["manifest"]
    new = Path(c["input"][0]).with_name("extra.jsonl")
    new.write_text('{"id":"b","text":"beta"}\n', encoding="utf-8")
    c["input"].append(str(new))
    with pytest.raises(RuntimeError, match="publication"):
        run_pipeline(c, fail_before_publish=True)
    assert json.loads((Path(c["output"]) / "manifest.json").read_text())["version"] == first["version"]
    assert len(clean_records(c)) == 1
    assert run_pipeline(c)["report"]["kept_records"] == 2


@pytest.mark.parametrize("backend", ["sqlite", "memory"])
def test_cross_file_incremental_dedup_and_links(setup_run, backend):
    c = setup_run([{"id": "a", "text": "alpha"}], deduplication={"backend": backend})
    run_pipeline(c)
    extra = Path(c["input"][0]).with_name("extra.jsonl")
    extra.write_text('{"id":"b","text":"alpha"}\n{"id":"c","text":"beta"}\n', encoding="utf-8")
    c["input"].append(str(extra))
    result = run_pipeline(c)
    assert result["report"]["read_records"] == 3
    assert result["report"]["exact_duplicates"] == 1
    db = sqlite3.connect(Path(c["output"]) / "state.sqlite")
    duplicate, representative = db.execute(
        "SELECT uid,representative FROM decisions WHERE status='exact_duplicate'"
    ).fetchone()
    assert duplicate != representative
    assert db.execute("SELECT status FROM decisions WHERE uid=?", (representative,)).fetchone()[0] == "kept"
    db.close()


def test_source_mutation_and_contract_change_refused(setup_run):
    c = setup_run([{"text": "alpha"}])
    run_pipeline(c)
    Path(c["input"][0]).write_text('{"text":"changed"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="source changed"):
        run_pipeline(c)
    c["filters"]["min_length"] = 10
    with pytest.raises(ValueError, match="configuration changed"):
        run_pipeline(c)


def test_single_and_multiple_process_results_identical(setup_run):
    records = [{"id": str(i), "text": f"unique {i % 8}"} for i in range(20)]
    c = setup_run(records)
    single = run_pipeline(c)["report"]
    single_records = list(delivered_records(c["output"]))
    c["workers"], c["output"] = 2, c["output"] + "-multi"
    multi = run_pipeline(c)["report"]
    assert single_records == list(delivered_records(c["output"]))
    for key in (
        "read_records",
        "status_counts",
        "filter_reason_hits",
        "length_distribution_upper_bound",
        "sources",
    ):
        assert single[key] == multi[key]


@pytest.mark.parametrize("keep,expected", [("first", "a"), ("last", "c")])
def test_exact_keep_policy_and_representative_chain(setup_run, keep, expected):
    c = setup_run([{"id": i, "text": "same"} for i in "abc"], deduplication={"keep": keep})
    report = run_pipeline(c)["report"]
    assert [r["id"] for r in clean_records(c)] == [expected]
    assert report["exact_duplicates"] == 2
    db = sqlite3.connect(Path(c["output"]) / "state.sqlite")
    rep = db.execute("SELECT uid FROM decisions WHERE status='kept'").fetchone()[0]
    assert all(
        r[0] == rep for r in db.execute("SELECT representative FROM decisions WHERE status='exact_duplicate'")
    )
    db.close()


@pytest.mark.parametrize("format", ["jsonl", "json", "parquet"])
def test_format_compatibility_and_parquet_roundtrip(setup_run, format):
    records = [{"id": "1", "text": "alpha", "metadata": {"tag": "synthetic"}}, {"id": "2", "text": "beta"}]
    c = setup_run(records, output_format="parquet")
    path = Path(c["input"][0]).with_suffix("." + format)
    if format == "json":
        path.write_text(json.dumps(records), encoding="utf-8")
    if format == "parquet":
        pa = pytest.importorskip("pyarrow")
        import pyarrow.parquet as pq

        # Explicit schema keeps missing optional metadata compatible across rows.
        pq.write_table(pa.Table.from_pylist(records), path)
    c["input"] = [str(path)]
    run_pipeline(c)
    actual = clean_records(c)
    assert [r["text"] for r in actual] == [r["text"] for r in records]
    assert actual[0]["metadata"] == records[0]["metadata"]
    shard = Path(c["output"]) / json.loads((Path(c["output"]) / "manifest.json").read_text())["shards"][0]
    assert [r.payload["text"] for r in read_records(shard, "roundtrip")] == ["alpha", "beta"]


def test_empty_input_is_valid_zero_report(setup_run):
    c = setup_run([])
    report = run_pipeline(c)["report"]
    assert report["read_records"] == report["kept_records"] == report["retention_ratio"] == 0
    assert clean_records(c) == []


def test_logging_cannot_append_to_input_or_config(tmp_path):
    source = tmp_path / "source.jsonl"
    source.write_text('{"text":"preserve this input"}')
    configuration = tmp_path / "config.yaml"
    configuration.write_text("input: [source.jsonl]\nlogging:\n  path: source.jsonl\n")
    with pytest.raises(ValueError, match="logging path conflicts"):
        load_config(configuration)
    assert source.read_text() == '{"text":"preserve this input"}'


def test_peak_memory_includes_shard_export_not_only_ingest(setup_run, monkeypatch):
    import data_pipeline.pipeline as pipeline
    import data_pipeline.writers as writers

    class Monitor:
        peak = 1

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    monitor = Monitor()
    original = writers.ShardWriter.write

    def observed_export(self, record):
        monitor.peak = 123456789
        original(self, record)

    monkeypatch.setattr(pipeline, "MemoryMonitor", lambda: monitor)
    monkeypatch.setattr(writers.ShardWriter, "write", observed_export)
    result = pipeline.run_pipeline(setup_run([{"text": "synthetic memory test"}]))
    assert result["report"]["peak_rss_bytes_parent_and_children"] == 123456789


def test_corrupt_array_never_publishes_partial_dataset(setup_run):
    c = setup_run()
    path = Path(c["input"][0]).with_suffix(".json")
    path.write_text('[{"text":"alpha"},{', encoding="utf-8")
    c["input"] = [str(path)]
    with pytest.raises(ValueError, match="corrupt JSON"):
        run_pipeline(c)
    assert not (Path(c["output"]) / "manifest.json").exists()


def test_discover_directory_does_not_read_unsupported_files(tmp_path):
    (tmp_path / "ignore.txt").write_text("anything")
    (tmp_path / "keep.jsonl").write_text("")
    assert [p.name for p in discover([str(tmp_path)])] == ["keep.jsonl"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("workers", 0),
        ("batch_size", True),
        ("schema", "bad"),
        ("output_format", "bad"),
        ("random_seed", "42"),
    ],
)
def test_invalid_configuration_is_rejected(field, value):
    c = load_config()
    c[field] = value
    with pytest.raises(ValueError):
        validate(c)


def test_config_relative_paths_and_cli_override(tmp_path):
    config = tmp_path / "settings.yaml"
    config.write_text("input: [data.jsonl]\noutput: result\nworkers: 2\n")
    c = load_config(config, {"workers": 1})
    assert c["input"] == [str(tmp_path / "data.jsonl")]
    assert c["workers"] == 1
    config.write_text("typo: true")
    with pytest.raises(ValueError, match="unknown"):
        load_config(config)


def test_cli_success_dry_run_and_failure_are_distinct(setup_run):
    c = setup_run([{"text": "example"}])
    args = [sys.executable, "-m", "data_pipeline", "run", "--input", *c["input"], "--output", c["output"]]
    result = subprocess.run(args + ["--dry-run"], capture_output=True, timeout=30)
    assert result.returncode == 0
    assert not Path(c["output"]).exists()
    assert subprocess.run(args, capture_output=True, timeout=30).returncode == 0
    assert subprocess.run(args + ["--workers", "0"], capture_output=True, timeout=30).returncode == 1


def test_output_cannot_be_a_source_directory(setup_run):
    c = setup_run([{"text": "alpha"}])
    c["input"] = [str(Path(c["input"][0]).parent)]
    with pytest.raises(ValueError, match="inside an input"):
        run_pipeline(c)


def test_processing_failure_rolls_back_batch(setup_run, monkeypatch):
    from data_pipeline.state import State

    c = setup_run([{"text": "alpha"}, {"text": "beta"}])
    original = State.insert

    def broken(self, result, uid, include_rejected=False):
        original(self, result, uid, include_rejected)
        if result["position"] == 2:
            raise RuntimeError("injected database write error")

    monkeypatch.setattr(State, "insert", broken)
    with pytest.raises(RuntimeError):
        run_pipeline(c)
    monkeypatch.setattr(State, "insert", original)
    report = run_pipeline(c)["report"]
    assert report["read_records"] == report["kept_records"] == 2


def test_simultaneous_output_lock_is_rejected(tmp_path):
    from data_pipeline.state import exclusive_run

    with exclusive_run(tmp_path):
        with pytest.raises(RuntimeError, match="another process"):
            with exclusive_run(tmp_path):
                pass


def test_retry_replays_worker_batch_without_duplicate_commit(setup_run, monkeypatch):
    import data_pipeline.pipeline as module

    c = setup_run([{"text": "alpha"}])
    original, attempts = module.transform_batch, []

    def flaky(*args):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("transient worker error")
        return original(*args)

    monkeypatch.setattr(module, "transform_batch", flaky)
    assert run_pipeline(c)["report"]["kept_records"] == 1
    assert len(attempts) == 2
