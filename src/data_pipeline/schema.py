"""Canonical training-data schemas; custom metadata can be preserved."""

from __future__ import annotations

import copy
from datetime import datetime
import math
from pathlib import PurePosixPath
from typing import Any
import unicodedata

FIELDS = {
    "pretrain": {"text": str},
    "sft": {"messages": list},
    "image_text": {"image": str, "text": str},
    "document_qa": {"document": str, "question": str, "answer": str},
    "multimodal": {"messages": list, "resources": list},
    "robotics": {
        "robot_type": str,
        "source": str,
        "modalities": list,
        "timestamp": (str, int, float),
        "resources": list,
        "instruction": str,
        "actions": list,
        "environment": dict,
    },
}
TYPE_NAMES = {"str": str, "int": int, "float": (int, float), "list": list, "dict": dict, "bool": bool}


def normalize(value: Any, form: str = "NFKC") -> Any:
    if isinstance(value, str):
        return unicodedata.normalize(form, value).replace("\r\n", "\n").replace("\r", "\n").strip()
    if isinstance(value, list):
        return [normalize(item, form) for item in value]
    if isinstance(value, dict):
        return {key: normalize(item, form) for key, item in value.items()}
    return value


def text_of(record: dict) -> str:
    if isinstance(record.get("text"), str):
        return record["text"]
    if "messages" in record:
        return "\n".join(
            m.get("content", "")
            for m in record["messages"]
            if isinstance(m, dict) and isinstance(m.get("content"), str)
        )
    return "\n".join(
        record[k] for k in ("document", "question", "answer", "instruction") if isinstance(record.get(k), str)
    )


def validate_record(payload: Any, config: dict) -> tuple[dict, list[str]]:
    if not isinstance(payload, dict):
        return {}, ["record_not_object"]

    def json_safe(value):
        if isinstance(value, dict):
            return all(isinstance(k, str) and json_safe(v) for k, v in value.items())
        if isinstance(value, list):
            return all(json_safe(v) for v in value)
        if isinstance(value, str):
            return not any(0xD800 <= ord(ch) <= 0xDFFF for ch in value)
        if isinstance(value, float):
            return math.isfinite(value)
        return value is None or isinstance(value, (bool, int))

    if not json_safe(payload):
        return {}, ["non_json_or_invalid_unicode_value"]
    record = copy.deepcopy(payload)
    # Mapping is source field -> canonical field; conflicting values are rejected.
    for old, new in config["field_mapping"].items():
        if old in record and old != new:
            if new in record and record[new] != record[old]:
                return {}, ["field_mapping_conflict"]
            record[new] = record.pop(old)
    record = normalize(record, config["unicode_form"])
    record.pop("_pipeline", None)  # Reserved system metadata cannot be supplied by an input.
    fields = FIELDS[config["schema"]]
    if not config["preserve_fields"]:
        allowed = (
            set(fields) | {"id", "domain", "split", "source", "language"} | set(config["required_fields"])
        )
        record = {k: v for k, v in record.items() if k in allowed}
    errors = []
    if "id" in record and (
        isinstance(record["id"], bool)
        or not isinstance(record["id"], (str, int))
        or str(record["id"]).strip() == ""
    ):
        errors.append("invalid_id")
    for field, kind in {**fields, **{k: TYPE_NAMES[v] for k, v in config["required_fields"].items()}}.items():
        value = record.get(field)
        if value is None or value == "" or value == []:
            errors.append(f"missing:{field}")
        elif not isinstance(value, kind) or (isinstance(value, bool) and kind is not bool):
            errors.append(f"type:{field}")
        elif isinstance(value, float) and not math.isfinite(value):
            errors.append(f"nonfinite:{field}")
    # Cleaning reads these optional fields even outside the conversational schemas.
    if isinstance(record.get("domain"), (list, dict)):
        errors.append("type:domain")
    if "messages" in record and not isinstance(record["messages"], list):
        errors.append("type:messages")
    if isinstance(record.get("messages"), list):
        messages = record["messages"]
        for m in messages:
            if (
                not isinstance(m, dict)
                or ("messages" in fields and m.get("role") not in ("system", "user", "assistant", "tool"))
                or not isinstance(m.get("content"), str)
                or not m["content"].strip()
            ):
                errors.append("invalid_message")
                break
        if config["schema"] == "sft" and not any(
            isinstance(m, dict) and m.get("role") == "assistant" for m in messages
        ):
            errors.append("missing_assistant")
    if "resources" in fields and isinstance(record.get("resources"), list):
        for resource in record["resources"]:
            if (
                not isinstance(resource, dict)
                or resource.get("modality") not in ("image", "audio", "video")
                or not isinstance(resource.get("path"), str)
                or not resource["path"]
            ):
                errors.append("invalid_resource")
                break
            path = PurePosixPath(resource["path"].replace("\\", "/"))
            if path.is_absolute() or ".." in path.parts or ":" in str(path):
                errors.append("unsafe_resource_path")
    if isinstance(record.get("image"), str):
        path = PurePosixPath(record["image"].replace("\\", "/"))
        if path.is_absolute() or ".." in path.parts or ":" in str(path):
            errors.append("unsafe_resource_path")
    if config["schema"] == "robotics":
        timestamp = record.get("timestamp")
        try:
            if isinstance(timestamp, str):
                datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            elif isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)) or timestamp < 0:
                raise ValueError("invalid timestamp")
        except ValueError:
            errors.append("invalid_timestamp")
        if record.get("modalities") and (
            not isinstance(record["modalities"], list)
            or any(x not in ("image", "audio", "video", "text", "environment") for x in record["modalities"])
        ):
            errors.append("invalid_modalities")
        if isinstance(record.get("actions"), list):
            for action in record["actions"]:
                if (
                    not isinstance(action, dict)
                    or not isinstance(action.get("name"), str)
                    or not isinstance(action.get("parameters", {}), dict)
                ):
                    errors.append("invalid_action")
                    break
    return record, list(dict.fromkeys(errors))
