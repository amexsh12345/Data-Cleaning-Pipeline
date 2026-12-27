import io
import json
from types import SimpleNamespace
import wave

import pytest

from data_pipeline.delivery import deliver_snapshot
from data_pipeline.evaluation import analyze_outputs
from data_pipeline.multimodal import (
    inspect_audio,
    inspect_image,
    resource_path,
    transform_image,
    validate_resources,
)
from data_pipeline.config import load_config
from data_pipeline.pipeline import run_pipeline
from data_pipeline.sources import bounded_download, fetch_source, source_url
from data_pipeline.synthesis import DeepSeekModel, MockModel, Response, generate_file


def test_bounded_download_limits_declared_and_streamed_bytes(tmp_path):
    class Reply(io.BytesIO):
        headers = {}

    with pytest.raises(ValueError, match="byte budget"):
        bounded_download(
            "https://example.invalid/data", tmp_path / "large", 3, opener=lambda *a, **kw: Reply(b"1234")
        )

    class Declared(Reply):
        headers = {"Content-Length": "100"}

    with pytest.raises(ValueError):
        bounded_download(
            "https://example.invalid/data", tmp_path / "declared", 3, opener=lambda *a, **kw: Declared(b"")
        )


def test_repository_urls_are_explicit_and_pinned():
    assert "/datasets/owner/repo/resolve/abc/" in source_url("hf", "owner/repo::a.jsonl", "abc")[0]
    assert "Revision=v1" in source_url("modelscope", "owner/repo::a.jsonl", "v1")[0]
    assert "datasetVersionNumber=3" in source_url("kaggle", "owner/repo::a.jsonl", "3")[0]
    with pytest.raises(ValueError):
        source_url("hf", "owner/repo::../secret.jsonl", "abc")


def test_fetch_source_manifest_limits_and_cached_checksum(tmp_path):
    class Reply(io.BytesIO):
        headers = {}

    def reply(*a, **kw):
        return Reply(b'{"text":"one"}\n{"text":"two"}\n')

    output = tmp_path / "source"
    result = fetch_source(
        "api",
        "https://example.invalid/data.jsonl",
        output,
        license_name="self-authored-test",
        revision="1",
        limit=1,
        opener=reply,
    )
    assert result["records"] == 1
    assert result["status"] == "complete"
    assert (
        fetch_source(
            "api",
            "https://example.invalid/data.jsonl",
            output,
            license_name="self-authored-test",
            revision="1",
            limit=1,
            opener=reply,
        )
        == result
    )
    (output / "data.jsonl").write_text("modified")
    with pytest.raises(ValueError, match="checksum"):
        fetch_source(
            "api",
            "https://example.invalid/data.jsonl",
            output,
            license_name="self-authored-test",
            revision="1",
            limit=1,
            opener=reply,
        )


def test_images_verify_resize_crop_blur_and_missing_resource(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    source = tmp_path / "source.png"
    Image.new("RGB", (80, 40), "white").save(source)
    assert inspect_image(source)["sharpness_laplacian_variance_thumbnail"] == 0
    result = transform_image(source, tmp_path / "crop.jpg", (20, 20), crop=True)
    assert result["width"] == result["height"] == 20
    config = load_config()["multimodal"]
    config.update(root=str(tmp_path), image_min_sharpness=1)
    assert "image_blur" in validate_resources({"image": "source.png"}, config)[0]
    assert "invalid_image_resource" in validate_resources({"image": "missing.png"}, config)[0]
    (tmp_path / "broken.png").write_bytes(b"not an image")
    with pytest.raises(OSError):
        inspect_image(tmp_path / "broken.png")
    with pytest.raises(ValueError):
        resource_path(tmp_path, "../outside.png")


def test_wav_metadata_silence_and_truncation(tmp_path):
    pytest.importorskip("numpy")
    path = tmp_path / "silence.wav"
    with wave.open(str(path), "wb") as handle:
        handle.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        handle.writeframes(b"\0\0" * 16000)
    info = inspect_audio(path)
    assert info == {"sample_rate": 16000, "channels": 1, "duration": 1.0, "silence_ratio": 1.0}
    path.write_bytes(path.read_bytes()[:-100])
    with pytest.raises(ValueError, match="truncated"):
        inspect_audio(path)


def test_mock_generation_resume_dedup_and_budget(tmp_path):
    source = tmp_path / "source.jsonl"
    source.write_text(
        '{"text":"first unique material"}\n{"text":"second unique material"}\n{"text":"first unique material"}\n'
    )
    output = tmp_path / "synthesis"
    with pytest.raises(RuntimeError, match="interruption"):
        generate_file(source, output, max_requests=10, rpm=1e6, fail_after=1)
    result = generate_file(source, output, max_requests=10, rpm=1e6)
    assert result["status_counts"] == {"accepted": 2, "rejected": 1}
    assert result["requests"] == 3 and result["estimated_cost"] == 0
    assert generate_file(source, output, max_requests=10, rpm=1e6)["requests"] == 3
    assert len((output / "generated.jsonl").read_text().splitlines()) == 2


def test_paid_requires_opt_in_and_vision_capability(tmp_path):
    with pytest.raises(ValueError, match="paid"):
        DeepSeekModel()
    source = tmp_path / "source.jsonl"
    source.write_text('{"text":"example"}')
    adapter = MockModel()
    adapter.vision = False
    with pytest.raises(ValueError, match="vision"):
        generate_file(source, tmp_path / "out", task="vqa", adapter=adapter)


def test_generation_reuses_saved_response_after_crash_before_result_commit(tmp_path, monkeypatch):
    import data_pipeline.synthesis as module

    source = tmp_path / "source.jsonl"
    source.write_text('{"text":"A unique synthetic document."}')

    class PaidMock(MockModel):
        paid, calls = True, 0

        def generate(self, *args):
            self.calls += 1
            return super().generate(*args)

    adapter = PaidMock()
    original = module.parse_structured

    def interrupted(content):
        raise RuntimeError("interrupted after saved remote response")

    monkeypatch.setattr(module, "parse_structured", interrupted)
    with pytest.raises(RuntimeError):
        generate_file(source, tmp_path / "out", adapter=adapter, allow_paid=True, max_requests=1)
    monkeypatch.setattr(module, "parse_structured", original)
    report = generate_file(source, tmp_path / "out", adapter=adapter, allow_paid=True, max_requests=1)
    assert adapter.calls == report["requests"] == 1
    assert report["status_counts"] == {"accepted": 1}


@pytest.mark.parametrize("task", ["sft", "rewrite", "expand", "augment"])
def test_all_text_synthesis_tasks_have_valid_structured_outputs(tmp_path, task):
    source = tmp_path / "source.jsonl"
    source.write_text('{"text":"A synthetic source document explains batch processing."}')
    report = generate_file(source, tmp_path / task, task=task)
    assert report["status_counts"] == {"accepted": 1}


def test_synthesis_transient_retry_invalid_output_and_sensitive_filter(tmp_path):
    source = tmp_path / "source.jsonl"
    source.write_text('{"text":"one"}\n{"text":"two"}')

    class Flaky(MockModel):
        calls = 0

        def generate(self, *args):
            self.calls += 1
            if self.calls == 1:
                raise TimeoutError()
            return Response('{"text":"fiction@example.invalid"}')

    result = generate_file(source, tmp_path / "out", adapter=Flaky(), task="rewrite", rpm=1e6)
    assert result["requests"] == 3
    assert result["status_counts"] == {"rejected": 2}

    class Invalid(MockModel):
        def generate(self, *args):
            return Response("not json")

    result = generate_file(source, tmp_path / "out-invalid", adapter=Invalid(), rpm=1e6)
    assert result["status_counts"] == {"rejected": 2}


def test_local_and_mock_hdfs_delivery_integrity_and_sql(tmp_path):
    source = tmp_path / "input.jsonl"
    source.write_text('{"text":"example"}\n')
    output = tmp_path / "pipeline"
    run_pipeline(load_config(overrides={"input": [str(source)], "output": str(output)}))
    result = deliver_snapshot(output, tmp_path / "delivery")
    assert result["files"] >= 7
    assert deliver_snapshot(output, tmp_path / "delivery")["already_delivered"]
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0)

    result = deliver_snapshot(output, "hdfs://test-cluster/data", hdfs=True, runner=runner)
    assert result["backend"] == "hdfs"
    assert calls[-1][2] == "-mv"
    pytest.importorskip("duckdb")
    assert analyze_outputs([output])[0]["retention"] == 1
    manifest = json.loads((output / "manifest.json").read_text())
    artifact = output / manifest["shards"][0]
    artifact.write_text("tampered")
    with pytest.raises(ValueError, match="corrupted"):
        deliver_snapshot(output, tmp_path / "another-delivery")
