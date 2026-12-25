"""Structured, resumable synthesis. Mock is default; no automatic paid API calls."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
from urllib.request import Request, urlopen

from .config import load_config
from .quality import features
from .readers import file_hash, read_records
from .schema import text_of, validate_record
from .state import exclusive_run
from .writers import atomic_json

PROMPTS = {
    "document_qa": "Create one grounded question and answer from this document. Return JSON with string fields document, question, answer. Document: {document}",
    "sft": "Create one instruction and answer grounded in this material. Return JSON with messages, a list of role/content objects including user and assistant. Material: {document}",
    "rewrite": "Rewrite without adding factual claims. Return JSON with one text string. Material: {document}",
    "expand": "Expand the explanation using only facts supported by the supplied material. Return JSON with one text string. Material: {document}",
    "augment": "Create a different phrasing while preserving facts, entities and numbers. Return JSON with one text string. Material: {document}",
    "image_caption": "Describe only visible content in the attached image. Return JSON with image and text string fields. Image reference: {image}",
    "vqa": "Create a grounded visual question and answer about the attached image. Return JSON with messages (user and assistant) and resources (image modality and path). Image reference: {image}",
}


@dataclass
class Response:
    content: str
    input_tokens: int = 0
    output_tokens: int = 0


class MockModel:
    name, vision, paid = "deterministic-mock", True, False

    def generate(self, prompt, record, task, max_tokens):
        document = record.get("document", record.get("text", "A synthetic document."))
        answer = document[:120]
        if task == "document_qa":
            value = {
                "document": document,
                "question": "What does the supplied document state?",
                "answer": answer,
            }
        elif task == "rewrite":
            value = {"text": document}
        elif task in {"expand", "augment"}:
            value = {"text": document + " [Synthetic mock augmentation for workflow testing.]"}
        elif task == "image_caption":
            value = {
                "image": record["image"],
                "text": "Synthetic mock caption for workflow testing; not a visual observation.",
            }
        else:
            value = {
                "messages": [
                    {"role": "user", "content": "Summarize the supplied material."},
                    {"role": "assistant", "content": answer},
                ]
            }
            if task == "vqa":
                value["resources"] = [{"modality": "image", "path": record["image"]}]
        content = json.dumps(value, ensure_ascii=False)
        return Response(content, len(prompt.split()), len(content.split()))


class DeepSeekModel:
    vision, paid = False, True

    def __init__(self, name="deepseek-chat", allow_paid=False, timeout=30, opener=urlopen):
        if not allow_paid:
            raise ValueError("paid generation requires explicit allow_paid=True / --allow-paid")
        self.key = os.environ.get("DEEPSEEK_API_KEY")
        if not self.key:
            raise ValueError("DEEPSEEK_API_KEY environment variable is required")
        self.name, self.timeout, self.opener = name, timeout, opener

    def generate(self, prompt, record, task, max_tokens):
        body = {
            "model": self.name,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        request = Request(
            "https://api.deepseek.com/chat/completions",
            json.dumps(body).encode(),
            headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json"},
        )
        with self.opener(request, timeout=self.timeout) as response:
            data = json.load(response)
        usage = data.get("usage", {})
        return Response(
            data["choices"][0]["message"]["content"],
            usage.get("prompt_tokens", 0),
            usage.get("completion_tokens", 0),
        )


class LocalQwenModel:
    paid = False

    def __init__(self, name, device="cpu"):
        if not name:
            raise ValueError("local Qwen requires an explicit model name or directory")
        from transformers import AutoConfig, AutoModelForCausalLM, AutoTokenizer

        config = AutoConfig.from_pretrained(name, local_files_only=True)
        self.vision = any(part in config.model_type for part in ("_vl", "vl_"))
        if self.vision:
            from transformers import AutoModelForImageTextToText, AutoProcessor

            self.model = (
                AutoModelForImageTextToText.from_pretrained(name, local_files_only=True).to(device).eval()
            )
            self.tokenizer = AutoProcessor.from_pretrained(name, local_files_only=True)
        else:
            self.model = AutoModelForCausalLM.from_pretrained(name, local_files_only=True).to(device).eval()
            self.tokenizer = AutoTokenizer.from_pretrained(name, local_files_only=True)
        self.name, self.device = name, device

    def generate(self, prompt, record, task, max_tokens):
        import torch

        if self.vision and task in {"vqa", "image_caption"}:
            content = [{"type": "image", "url": record["_resolved_image"]}, {"type": "text", "text": prompt}]
            inputs = self.tokenizer.apply_chat_template(
                [{"role": "user", "content": content}],
                tokenize=True,
                add_generation_prompt=True,
                return_dict=True,
                return_tensors="pt",
            ).to(self.device)
        else:
            rendered = self.tokenizer.apply_chat_template(
                [{"role": "user", "content": prompt}], tokenize=False, add_generation_prompt=True
            )
            inputs = self.tokenizer(rendered, return_tensors="pt").to(self.device)
        length = inputs["input_ids"].shape[-1]
        with torch.inference_mode():
            output = self.model.generate(**inputs, max_new_tokens=max_tokens, do_sample=False)
        tokens = output[0, length:]
        return Response(self.tokenizer.decode(tokens, skip_special_tokens=True), length, len(tokens))


def parse_structured(content):
    content = content.strip()
    if content.startswith("```"):
        content = content.split("\n", 1)[1].rsplit("```", 1)[0]
    value = json.loads(content)
    if not isinstance(value, dict):
        raise ValueError("generated result must be an object")
    return value


def generate_file(
    input_path,
    output,
    *,
    provider="mock",
    model=None,
    task="document_qa",
    allow_paid=False,
    max_requests=20,
    max_tokens=256,
    rpm=60,
    timeout=30,
    price_per_million=0.0,
    retries=2,
    languages=None,
    keywords=None,
    prompt_template=None,
    adapter=None,
    fail_after=None,
    retry_ambiguous=False,
):
    if task not in PROMPTS or min(max_requests, max_tokens, rpm, timeout) <= 0 or retries < 0:
        raise ValueError("invalid generation parameters")
    if price_per_million < 0:
        raise ValueError("price estimate must be nonnegative")
    adapter = (
        adapter
        or {
            "mock": lambda: MockModel(),
            "deepseek": lambda: DeepSeekModel(model or "deepseek-chat", allow_paid, timeout),
            "qwen": lambda: LocalQwenModel(model),
        }[provider]()
    )
    if adapter.paid and not allow_paid:
        raise ValueError("paid adapter requires explicit opt-in")
    if task in {"image_caption", "vqa"} and not adapter.vision:
        raise ValueError("task requires a vision-language model")
    input_path, output = Path(input_path).resolve(), Path(output)
    template = prompt_template or PROMPTS[task]
    contract = {
        "input_hash": file_hash(input_path),
        "provider": provider,
        "model": adapter.name,
        "task": task,
        "template": template,
        "max_tokens": max_tokens,
        "languages": languages or [],
        "keywords": keywords or [],
    }
    with exclusive_run(output):
        db = sqlite3.connect(output / "generation.sqlite")
        try:
            db.executescript("""CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT);
                CREATE TABLE IF NOT EXISTS results(uid TEXT PRIMARY KEY,status TEXT,payload TEXT,reason TEXT);
                CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY,uid TEXT,status TEXT,input_tokens INTEGER DEFAULT 0,
                                                  output_tokens INTEGER DEFAULT 0,estimated_cost REAL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS fingerprints(hash TEXT PRIMARY KEY,uid TEXT);""")
            if "response" not in {row[1] for row in db.execute("PRAGMA table_info(requests)")}:
                with db:
                    db.execute("ALTER TABLE requests ADD COLUMN response TEXT")
            prior = db.execute("SELECT value FROM meta WHERE key='contract'").fetchone()
            if prior and json.loads(prior[0]) != contract:
                raise ValueError("generation contract changed; use a new output directory")
            with db:
                db.execute("INSERT OR REPLACE INTO meta VALUES ('contract',?)", (json.dumps(contract),))
            if (
                adapter.paid
                and db.execute("SELECT count(*) FROM requests WHERE status='inflight'").fetchone()[0]
                and not retry_ambiguous
            ):
                raise RuntimeError(
                    "ambiguous paid request after interruption; reconcile usage before explicit retry"
                )
            requests = db.execute("SELECT count(*) FROM requests").fetchone()[0]
            completed, last_call = 0, 0.0
            for envelope in read_records(input_path, input_path.name):
                uid = f"{contract['input_hash']}:{envelope.position}"
                if db.execute("SELECT 1 FROM results WHERE uid=?", (uid,)).fetchone():
                    continue
                if envelope.error or not isinstance(envelope.payload, dict):
                    with db:
                        db.execute("INSERT INTO results VALUES (?,'rejected',NULL,'invalid_source')", (uid,))
                    continue
                record = dict(envelope.payload)
                if task in {"vqa", "image_caption"}:
                    from .multimodal import resource_path

                    record["_resolved_image"] = str(resource_path(input_path.parent, record["image"]))
                prompt = template.format(
                    document=record.get("document", record.get("text", "")), image=record.get("image", "")
                )
                saved = db.execute(
                    "SELECT response,input_tokens,output_tokens FROM requests WHERE uid=? AND status='complete' AND response IS NOT NULL ORDER BY id DESC LIMIT 1",
                    (uid,),
                ).fetchone()
                response = Response(*saved) if saved else None
                failure = "request_failed"
                for attempt in range(retries + 1):
                    if response is not None:
                        break
                    if requests >= max_requests:
                        break
                    if last_call:
                        time.sleep(max(0, 60 / rpm - (time.monotonic() - last_call)))
                    last_call = time.monotonic()
                    with db:
                        request_id = db.execute(
                            "INSERT INTO requests(uid,status) VALUES (?,'inflight')", (uid,)
                        ).lastrowid
                    requests += 1
                    try:
                        response = adapter.generate(prompt, record, task, max_tokens)
                        estimate = (
                            (response.input_tokens + response.output_tokens) * price_per_million / 1_000_000
                        )
                        with db:
                            db.execute(
                                "UPDATE requests SET status='complete',input_tokens=?,output_tokens=?,estimated_cost=?,response=? WHERE id=?",
                                (
                                    response.input_tokens,
                                    response.output_tokens,
                                    estimate,
                                    response.content,
                                    request_id,
                                ),
                            )
                        break
                    except (OSError, TimeoutError, RuntimeError):
                        with db:
                            db.execute("UPDATE requests SET status='failed' WHERE id=?", (request_id,))
                if response is None:
                    # A budget or transient failure remains retryable on an explicitly extended run.
                    break
                try:
                    generated = parse_structured(response.content)
                    schema = {
                        "document_qa": "document_qa",
                        "sft": "sft",
                        "rewrite": "pretrain",
                        "expand": "pretrain",
                        "augment": "pretrain",
                        "image_caption": "image_text",
                        "vqa": "multimodal",
                    }[task]
                    c = load_config(overrides={"schema": schema})
                    generated, errors = validate_record(generated, c)
                    if errors:
                        raise ValueError("schema")
                    text = text_of(generated)
                    metrics = features(text)
                    if metrics["pii"] or (languages and metrics["language"] not in languages):
                        raise ValueError("sensitive_or_language")
                    if keywords and any(word.casefold() in text.casefold() for word in keywords):
                        raise ValueError("keyword")
                    fingerprint = hashlib.sha256(" ".join(text.casefold().split()).encode()).hexdigest()
                    if db.execute("SELECT 1 FROM fingerprints WHERE hash=?", (fingerprint,)).fetchone():
                        raise ValueError("duplicate")
                    generated["_synthesis"] = {
                        "provider": provider,
                        "model": adapter.name,
                        "task": task,
                        "source_hash": contract["input_hash"],
                        "position": envelope.position,
                        "mock": provider == "mock",
                    }
                    with db:
                        db.execute(
                            "INSERT INTO results VALUES (?,'accepted',?,NULL)",
                            (uid, json.dumps(generated, ensure_ascii=False)),
                        )
                        db.execute("INSERT INTO fingerprints VALUES (?,?)", (fingerprint, uid))
                except (ValueError, KeyError, TypeError):
                    failure = "invalid_sensitive_language_or_duplicate_generation"
                    with db:
                        db.execute("INSERT INTO results VALUES (?,'rejected',NULL,?)", (uid, failure))
                completed += 1
                if fail_after and completed >= fail_after:
                    raise RuntimeError("injected generation interruption")
            staging = output / "generated.jsonl.tmp"
            with staging.open("w", encoding="utf-8") as handle:
                for (payload,) in db.execute(
                    "SELECT payload FROM results WHERE status='accepted' ORDER BY rowid"
                ):
                    handle.write(payload + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(staging, output / "generated.jsonl")
            usage = db.execute(
                "SELECT count(*),coalesce(sum(input_tokens),0),coalesce(sum(output_tokens),0),coalesce(sum(estimated_cost),0) FROM requests"
            ).fetchone()
            report = {
                "requests": usage[0],
                "input_tokens": usage[1],
                "output_tokens": usage[2],
                "estimated_cost": usage[3],
                "price_per_million_assumed": price_per_million,
                "cost_is_estimate": True,
                "provider": provider,
                "status_counts": dict(db.execute("SELECT status,count(*) FROM results GROUP BY status")),
                "generated_sha256": file_hash(output / "generated.jsonl"),
                "limitation": "timeouts may have consumed remote tokens; estimates exclude unreported usage",
            }
            atomic_json(output / "generation_report.json", report)
            return report
        finally:
            db.close()
