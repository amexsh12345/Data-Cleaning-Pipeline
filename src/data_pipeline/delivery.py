"""Manifest-selected local and optional HDFS delivery with integrity checks."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import uuid

from .readers import file_hash
from .writers import atomic_json


def deliver_snapshot(output, destination, *, hdfs=False, dry_run=False, runner=subprocess.run):
    output = Path(output).resolve()
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    files = []
    for entry in manifest["files"]:
        path = (output / entry["path"]).resolve()
        if output not in path.parents or file_hash(path) != entry["sha256"]:
            raise ValueError("unsafe or corrupted delivery artifact")
        files.append((path, entry["path"]))
    if hdfs:
        if not destination.startswith("hdfs://") or any(c in destination for c in "\r\n"):
            raise ValueError("HDFS destination must be an hdfs:// URI")
        final = destination.rstrip("/") + "/" + manifest["version"]
        staging = final + ".staging-" + uuid.uuid4().hex
        plan = [["hdfs", "dfs", "-mkdir", "-p", staging]]
        for path, relative in files:
            parent = str(Path(relative).parent).replace("\\", "/")
            plan.extend(
                [
                    ["hdfs", "dfs", "-mkdir", "-p", staging + "/" + parent],
                    ["hdfs", "dfs", "-put", str(path), staging + "/" + relative],
                ]
            )
        plan.extend(
            [
                ["hdfs", "dfs", "-put", str(output / "manifest.json"), staging + "/manifest.json"],
                ["hdfs", "dfs", "-mv", staging, final],
            ]
        )
        if not dry_run:
            for command in plan:
                runner(command, check=True, capture_output=True, timeout=180)
        return {
            "backend": "hdfs",
            "dry_run": dry_run,
            "version": manifest["version"],
            "commands": plan,
            "verification": "client command completion only; no real cluster verified by this project",
        }
    root = Path(destination).resolve()
    if root == output or output in root.parents:
        raise ValueError("delivery destination cannot be inside pipeline output")
    final = root / manifest["version"]
    if final.exists():
        prior = json.loads((final / "manifest.json").read_text(encoding="utf-8"))
        if prior != manifest:
            raise ValueError("destination version conflict")
        for entry in files:
            if file_hash(final / entry[1]) != file_hash(entry[0]):
                raise ValueError("destination content was modified")
        return {"backend": "local", "version": manifest["version"], "already_delivered": True}
    if not dry_run:
        temporary = root / (".staging-" + uuid.uuid4().hex)
        temporary.mkdir(parents=True)
        for source, relative in files:
            target = temporary / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            if file_hash(source) != file_hash(target):
                raise ValueError("copy checksum mismatch")
        atomic_json(temporary / "manifest.json", manifest)
        temporary.rename(final)
    return {"backend": "local", "version": manifest["version"], "files": len(files), "dry_run": dry_run}
