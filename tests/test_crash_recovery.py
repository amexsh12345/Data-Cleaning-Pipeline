"""Kill a real CLI process after SQLite commits, then recover in a fresh process."""

import json
import sqlite3
import subprocess
import sys
import time

from data_pipeline.writers import delivered_records


def test_abrupt_process_kill_and_fresh_process_resume(tmp_path):
    source, output = tmp_path / "input.jsonl", tmp_path / "out"
    count = 12000
    with source.open("w", encoding="utf-8") as handle:
        for i in range(count):
            handle.write(json.dumps({"id": str(i), "text": f"Crash recovery unique record {i}"}) + "\n")
    command = [
        sys.executable,
        "-m",
        "data_pipeline",
        "run",
        "--input",
        str(source),
        "--output",
        str(output),
        "--batch-size",
        "32",
    ]
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    observed = 0
    deadline = time.monotonic() + 20
    try:
        while time.monotonic() < deadline and process.poll() is None:
            database = output / "state.sqlite"
            if database.exists():
                try:
                    with sqlite3.connect(database, timeout=0.1) as connection:
                        observed = connection.execute("SELECT count(*) FROM decisions").fetchone()[0]
                except sqlite3.OperationalError:
                    pass
            if observed >= 64:
                break
            time.sleep(0.01)
        assert 0 < observed < count, "expected to observe a partial committed dataset"
        process.kill()
        process.wait(timeout=10)
        assert not (output / "manifest.json").exists()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
    completed = subprocess.run(command + ["--workers", "2"], capture_output=True, timeout=60)
    assert completed.returncode == 0, completed.stderr.decode(errors="replace")
    ids = [r["id"] for r in delivered_records(output)]
    assert ids == [str(i) for i in range(count)]
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    completed = subprocess.run(command, capture_output=True, timeout=30)
    assert completed.returncode == 0
    assert (
        json.loads((output / "manifest.json").read_text(encoding="utf-8"))["version"] == manifest["version"]
    )
