import json

import pytest

from data_pipeline.cleaning import transform
from data_pipeline.config import load_config
from data_pipeline.deduplication import MinHashDeduplicator, SemanticDeduplicator, shingles
from data_pipeline.evaluation import classification_metrics, split_leakage
from data_pipeline.quality import features, language
from data_pipeline.readers import Record
from data_pipeline.schema import validate_record


@pytest.mark.parametrize(
    "schema,record",
    [
        ("pretrain", {"text": "example"}),
        (
            "sft",
            {
                "messages": [
                    {"role": "user", "content": "question"},
                    {"role": "assistant", "content": "answer"},
                ]
            },
        ),
        ("image_text", {"image": "assets/a.png", "text": "caption"}),
        ("document_qa", {"document": "context", "question": "question", "answer": "answer"}),
        (
            "multimodal",
            {
                "messages": [{"role": "user", "content": "look"}],
                "resources": [{"modality": "image", "path": "assets/a.png"}],
            },
        ),
        (
            "robotics",
            {
                "robot_type": "sim",
                "source": "synthetic",
                "modalities": ["environment"],
                "timestamp": 1.0,
                "resources": [{"modality": "image", "path": "a.png"}],
                "instruction": "observe",
                "actions": [{"name": "annotate", "parameters": {}}],
                "environment": {},
            },
        ),
    ],
)
def test_supported_schemas(schema, record):
    c = load_config(overrides={"schema": schema})
    assert validate_record(record, c)[1] == []


def test_mapping_unicode_custom_fields_and_required_types():
    c = load_config(overrides={"field_mapping": {"body": "text"}, "required_fields": {"score": "float"}})
    record, errors = validate_record({"body": " Ｈｅｌｌｏ\r\nworld ", "score": 2, "custom": True}, c)
    assert not errors
    assert record["text"] == "Hello\nworld"
    assert record["custom"] is True
    assert validate_record({"body": "hello", "text": "different", "score": 1}, c)[1] == [
        "field_mapping_conflict"
    ]
    assert "type:score" in validate_record({"body": "hello", "score": True}, c)[1]


@pytest.mark.parametrize("record", [None, [], {"text": None}, {"text": ""}, {"text": 8}])
def test_illegal_records_rejected(record):
    assert validate_record(record, load_config())[1]


def test_reserved_metadata_and_path_traversal():
    c = load_config(overrides={"schema": "multimodal"})
    record = {
        "messages": [{"role": "user", "content": "look"}],
        "resources": [{"modality": "image", "path": "../secret.png"}],
        "_pipeline": {"status": "kept"},
    }
    cleaned, errors = validate_record(record, c)
    assert "unsafe_resource_path" in errors
    assert "_pipeline" not in cleaned


@pytest.mark.parametrize(
    "action,status,flag",
    [
        ("keep", "kept", False),
        ("mark", "kept", True),
        ("filter", "filtered", True),
        ("quarantine", "quarantined", True),
    ],
)
def test_rule_actions_are_distinct(action, status, flag):
    c = load_config(overrides={"filters": {"keywords": ["blocked"], "keyword_action": action}})
    result = transform(Record("file", 1, {"text": "a blocked example"}), c)
    assert result["status"] == status
    assert ("keyword" in result["flags"]) == flag


def test_pii_not_logged_and_multiple_reasons_count_once(caplog):
    c = load_config(
        overrides={"filters": {"pii_action": "quarantine", "regex": ["example"], "max_length": 4}}
    )
    result = transform(Record("file", 1, {"text": "fiction@example.invalid"}), c)
    assert result["status"] == "quarantined"
    assert set(result["reasons"]) == {"length", "regex", "pii"}
    assert "fiction@example.invalid" not in caplog.text


def test_html_parser_flushes_trailing_incomplete_entities_and_comparisons():
    c = load_config()
    for text in ("!@#$%^&*" * 3 + "14", "a < b & c", "trailing &unfinished"):
        result = transform(Record("synthetic", 1, {"text": text}), c)
        assert result["text"] == text


def test_length_rule_can_mark_without_deleting():
    c = load_config(overrides={"filters": {"min_length": 100, "length_action": "mark"}})
    result = transform(Record("synthetic", 1, {"text": "short"}), c)
    assert result["status"] == "kept" and "length" in result["flags"]


@pytest.mark.parametrize("value", [float("nan"), float("inf"), "\ud800"])
def test_nonfinite_and_invalid_unicode_are_isolated(value):
    c = load_config()
    result = transform(Record("synthetic", 1, {"text": "safe", "extra": value}), c)
    assert result["status"] == "validation_failed"


def test_html_control_garble_repetition_and_domain_thresholds():
    c = load_config(overrides={"filters": {"max_repetition_ratio": 0.1, "domain_thresholds": {"code": 0.99}}})
    result = transform(Record("file", 1, {"text": "<script>hidden</script><p>hello\x00 world</p>"}), c)
    assert result["text"] == "hello world"
    repeated = transform(Record("file", 2, {"text": "same paragraph\nsame paragraph\nsame paragraph"}), c)
    assert "repetition" in repeated["reasons"]
    assert features("\ufffd\ufffd")["garbled_ratio"] == 1
    assert transform(Record("f", 3, {"text": "x = 2", "domain": "code"}), c)["status"] == "filtered"


def test_language_fallback_is_script_only_and_langid_is_available():
    assert language("中文语言识别测试")[0] == "zh"
    assert language("bonjour tout le monde")[0] == "latin"
    pytest.importorskip("langid")
    assert (
        language(
            "This is a long English sentence about reliable engineering and language identification.",
            "langid",
        )[0]
        == "en"
    )


def test_minhash_verifies_candidates_and_ignores_short_empty_texts():
    pytest.importorskip("datasketch")
    text = "这是一个包含多个句子的中文训练样本，需要进行近似重复检查并保留来源追踪信息。" * 3
    dedup = MinHashDeduplicator(threshold=0.7, min_chars=12)
    dedup.add("representative", text)
    assert dedup.find(text + "新增结尾")[0] == "representative"
    assert dedup.find("") is None and dedup.find("短文本") is None
    assert shingles("中 文", 2) == {"中文"}
    # Force a false positive candidate; exact Jaccard verification must reject it.
    dedup.lsh.query = lambda signature: ["representative"]
    assert dedup.find("abcdefghijklmnopqrstuvwxzy") is None


def test_semantic_exact_search_with_injected_encoder():
    np = pytest.importorskip("numpy")

    class Encoder:
        def encode(self, texts, normalize_embeddings=True):
            return np.asarray([[1, 0] if text.startswith("same") else [0, 1] for text in texts])

    dedup = SemanticDeduplicator(encoder=Encoder(), threshold=0.9)
    dedup.add("one", "same first")
    assert dedup.find("same paraphrase")[0] == "one"
    assert dedup.find("unrelated") is None


def test_split_leakage_checks_all_splits_without_same_split_hiding():
    pytest.importorskip("datasketch")
    records = [
        {"id": str(i), "split": split, "text": "same content for a split leakage demonstration"}
        for i, split in enumerate(["train", "train", "validation", "test"])
    ]
    result = split_leakage(records)
    assert {r["representative_split"] for r in result["overlaps"] if r["split"] == "test"} == {
        "train",
        "validation",
    }
    assert all(r["split"] != r["representative_split"] for r in result["overlaps"])


def test_metrics_have_real_false_positives_and_false_negatives():
    result = classification_metrics([True, True, False, False], [True, False, True, False])
    assert result["precision"] == result["recall"] == result["f1"] == 0.5
    assert result["false_deletion_rate"] == result["missed_duplicate_rate"] == 0.5


def test_example_robotics_all_valid():
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "examples" / "robotics.jsonl"
    c = load_config(overrides={"schema": "robotics"})
    for line in path.read_text(encoding="utf-8").splitlines():
        assert validate_record(json.loads(line), c)[1] == []
