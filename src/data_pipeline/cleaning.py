"""Pure per-record transformation suitable for bounded process workers."""

from __future__ import annotations

import hashlib
import html
from html.parser import HTMLParser
import json
import re

from .quality import features
from .readers import Record
from .schema import text_of, validate_record


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        elif tag in {"br", "p", "div", "li"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean_text(text: str, filters: dict) -> str:
    if filters["strip_html"]:
        parser = _HTMLText()
        parser.feed(text)
        parser.close()
        text = html.unescape("".join(parser.parts))
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    if filters["collapse_whitespace"]:
        text = " ".join(text.split())
    return text.strip()


def transform(envelope: Record, config: dict) -> dict:
    result = {
        "source": envelope.source,
        "position": envelope.position,
        "raw_hash": envelope.raw_hash
        or hashlib.sha256(json.dumps(envelope.payload, sort_keys=True, default=str).encode()).hexdigest(),
        "status": "kept",
        "reasons": [],
        "flags": [],
    }
    if envelope.error:
        return {**result, "status": "parse_failed", "reasons": [envelope.error]}
    record, errors = validate_record(envelope.payload, config)
    if errors:
        return {**result, "status": "validation_failed", "reasons": errors}
    original_text = text_of(record)
    # Raw-text mode uses the original source text, before Unicode or whitespace normalization.
    raw_record = dict(envelope.payload)
    for old, new in config["field_mapping"].items():
        if old in raw_record:
            raw_record[new] = raw_record[old]
    result["raw_text_hash"] = hashlib.sha256(text_of(raw_record).encode("utf-8")).hexdigest()
    f = config["filters"]
    before = features(original_text, config["quality"]["language_backend"])
    for key in ("text", "document", "question", "answer", "instruction"):
        if isinstance(record.get(key), str):
            record[key] = clean_text(record[key], f)
    for message in record.get("messages", []):
        message["content"] = clean_text(message["content"], f)
    text = text_of(record)
    metrics = features(text, config["quality"]["language_backend"])
    metrics["domain"] = str(record.get("domain", "unspecified"))
    metrics["repetition_ratio"] = max(before["repetition_ratio"], metrics["repetition_ratio"])
    metrics["score"] = max(
        0.0, metrics["effective_ratio"] * (1 - metrics["repetition_ratio"]) * (1 - metrics["garbled_ratio"])
    )
    _, cleaned_errors = validate_record(record, config)
    if cleaned_errors:
        return {
            **result,
            "status": "validation_failed",
            "reasons": cleaned_errors,
            "record": record,
            "text": text,
            "metrics": metrics,
        }
    hits: list[tuple[str, str]] = []
    if not f["min_length"] <= len(text) <= f["max_length"]:
        hits.append(("length", f["length_action"]))
    if metrics["garbled_ratio"] > f["max_garbled_ratio"]:
        hits.append(("garbled", f["quality_action"]))
    if metrics["special_ratio"] > f["max_special_ratio"]:
        hits.append(("special_ratio", f["quality_action"]))
    if metrics["repetition_ratio"] > f["max_repetition_ratio"] or metrics["max_char_run"] > f["max_char_run"]:
        hits.append(("repetition", f["quality_action"]))
    keyword_hit = (
        any(keyword.casefold() in text.casefold() for keyword in f["keywords"])
        if f["keyword_mode"] == "substring"
        else any(
            re.search(r"\b" + re.escape(keyword) + r"\b", text, re.IGNORECASE) for keyword in f["keywords"]
        )
    )
    if keyword_hit:
        hits.append(("keyword", f["keyword_action"]))
    if any(re.search(pattern, text) for pattern in f["regex"]):
        hits.append(("regex", f["regex_action"]))
    if metrics["pii"]:
        hits.append(("pii", f["pii_action"]))
    if f["languages"] and metrics["language"] not in f["languages"]:
        hits.append(("language", f["quality_action"]))
    threshold = f["domain_thresholds"].get(record.get("domain", ""), f["min_quality"])
    if metrics["score"] < threshold:
        hits.append(("quality_score", f["quality_action"]))
    for reason, action in hits:
        if action != "keep":
            result["flags"].append(reason)
        if action in {"filter", "quarantine"}:
            result["reasons"].append(reason)
            # Quarantine takes precedence, but each record has only one terminal status.
            if result["status"] != "quarantined":
                result["status"] = "quarantined" if action == "quarantine" else "filtered"
    if config["multimodal"]["validate_resources"] and result["status"] == "kept":
        from .multimodal import validate_resources

        errors, media_metrics = validate_resources(record, config["multimodal"])
        metrics["media"] = media_metrics
        if errors:
            result["status"], result["reasons"] = "quarantined", errors
    result.update(
        record=record,
        text=text,
        metrics=metrics,
        content_hash=hashlib.sha256(text.casefold().encode()).hexdigest(),
    )
    return result


def transform_batch(batch: list[Record], config: dict) -> list[dict]:
    return [transform(envelope, config) for envelope in batch]
