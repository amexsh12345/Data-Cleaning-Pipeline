"""Explicit, licensed, size-bounded single-file public dataset acquisition.

Repository syntax: owner/dataset::relative/file.jsonl. This avoids implicit whole-repo downloads.
"""

from __future__ import annotations

import itertools
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen
import zipfile

from .readers import file_hash, read_records
from .state import exclusive_run
from .writers import atomic_json


def source_url(provider, dataset, revision):
    if provider == "api":
        url = urlsplit(dataset)
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            raise ValueError("public API must be HTTPS; credentials belong in environment variables")
        name = PurePosixPath(url.path).name
        return dataset, name if Path(name).suffix in {".json", ".jsonl", ".parquet"} else "api.jsonl"
    if "::" not in dataset:
        raise ValueError("repository sources require owner/dataset::file.jsonl")
    repository, name = dataset.split("::", 1)
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or path.suffix not in {".json", ".jsonl", ".parquet"}:
        raise ValueError("source file must be a safe JSON, JSONL or Parquet path")
    if len(repository.split("/")) != 2 or any(not p for p in repository.split("/")):
        raise ValueError("repository must be owner/name")
    repository = quote(repository, safe="/")
    if provider == "hf":
        url = f"https://huggingface.co/datasets/{repository}/resolve/{quote(revision, safe='')}/{quote(name)}"
    elif provider == "modelscope":
        url = f"https://modelscope.cn/api/v1/datasets/{repository}/repo?" + urlencode(
            {"Revision": revision, "FilePath": name}
        )
    elif provider == "kaggle":
        if not revision.isdigit():
            raise ValueError("Kaggle revision must be the numeric dataset version")
        url = f"https://www.kaggle.com/api/v1/datasets/download/{repository}/{quote(name)}?datasetVersionNumber={revision}"
    else:
        raise ValueError("unsupported provider")
    return url, path.name


def bounded_download(url, destination: Path, max_bytes: int, *, timeout=30, opener=urlopen):
    headers = {"User-Agent": "llm-data-pipeline/0.2"}
    token = os.environ.get("DATA_SOURCE_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    with opener(Request(url, headers=headers), timeout=timeout) as response:
        declared = response.headers.get("Content-Length")
        if declared is not None and int(declared) > max_bytes:
            raise ValueError("download exceeds configured byte budget")
        consumed = 0
        with destination.open("xb") as handle:
            while chunk := response.read(min(65536, max_bytes - consumed + 1)):
                consumed += len(chunk)
                if consumed > max_bytes:
                    raise ValueError("download exceeded byte budget")
                handle.write(chunk)
            handle.flush()
            os.fsync(handle.fileno())
    return consumed


def fetch_source(
    provider,
    dataset,
    output,
    *,
    license_name,
    revision,
    limit=100,
    split="train",
    max_bytes=10_000_000,
    max_download_bytes=50_000_000,
    opener=urlopen,
):
    if not license_name.strip() or license_name.lower() in {"unknown", "none"}:
        raise ValueError("explicit dataset license is required")
    if not revision.strip() or min(limit, max_bytes, max_download_bytes) <= 0:
        raise ValueError("revision and positive acquisition limits are required")
    url, name = source_url(provider, dataset, revision)
    output = Path(output)
    contract = {
        "provider": provider,
        "request_fingerprint": hashlib.sha256(url.encode()).hexdigest(),
        "dataset": dataset.split("?")[0],
        "license": license_name,
        "revision": revision,
        "split": split,
        "limit": limit,
        "max_bytes": max_bytes,
    }
    with exclusive_run(output):
        manifest_path = output / "source_manifest.json"
        if manifest_path.exists():
            prior = json.loads(manifest_path.read_text(encoding="utf-8"))
            if prior.get("contract") != contract:
                raise ValueError("source acquisition contract changed; use a new output directory")
            if prior.get("status") == "complete":
                if file_hash(output / "data.jsonl") != prior["sha256"]:
                    raise ValueError("cached source checksum mismatch")
                return prior
        # Each attempt gets its own directory; failed/partial files are retained for inspection.
        import uuid

        attempt = output / ("attempt-" + uuid.uuid4().hex)
        attempt.mkdir()
        downloaded = attempt / name
        manifest = {"contract": contract, "status": "downloading"}
        atomic_json(manifest_path, manifest)
        try:
            consumed = bounded_download(url, downloaded, max_download_bytes, opener=opener)
            if zipfile.is_zipfile(downloaded):
                with zipfile.ZipFile(downloaded) as archive:
                    entries = [f for f in archive.infolist() if not f.is_dir()]
                    if len(entries) != 1 or entries[0].file_size > max_download_bytes:
                        raise ValueError("only one bounded dataset file may be extracted")
                    unzipped = attempt / ("extracted" + Path(name).suffix)
                    with archive.open(entries[0]) as src, unzipped.open("xb") as dst:
                        while chunk := src.read(65536):
                            dst.write(chunk)
                    downloaded = unzipped
            count, size = 0, 0
            staging = attempt / "sample.jsonl"
            with staging.open("w", encoding="utf-8", newline="\n") as handle:
                for envelope in itertools.islice(read_records(downloaded, name), limit):
                    if envelope.error or not isinstance(envelope.payload, dict):
                        raise ValueError("source contains invalid records")
                    line = json.dumps(envelope.payload, ensure_ascii=False) + "\n"
                    size += len(line.encode("utf-8"))
                    if size > max_bytes:
                        raise ValueError("sample exceeds output byte budget")
                    handle.write(line)
                    count += 1
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(staging, output / "data.jsonl")
            manifest.update(
                status="complete",
                records=count,
                bytes=size,
                downloaded_bytes=consumed,
                sha256=file_hash(output / "data.jsonl"),
            )
            atomic_json(manifest_path, manifest)
            return manifest
        except Exception:
            manifest["status"] = "failed"
            atomic_json(manifest_path, manifest)
            raise
