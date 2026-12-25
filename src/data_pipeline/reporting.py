"""Streaming statistics and self-contained, escaped, offline reports."""

from __future__ import annotations

from collections import Counter, defaultdict
import csv
import html
import json
import threading
import time


class MemoryMonitor:
    def __init__(self):
        self.peak = 0
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        import psutil

        process = psutil.Process()
        while not self.stop_event.is_set():
            total = 0
            try:
                for p in [process, *process.children(recursive=True)]:
                    try:
                        total += p.memory_info().rss
                    except psutil.Error:
                        pass
            except psutil.Error:
                pass
            self.peak = max(total, self.peak)
            self.stop_event.wait(0.02)

    def __enter__(self):
        self.thread.start()
        time.sleep(0.001)
        return self

    def __exit__(self, *args):
        self.stop_event.set()
        self.thread.join()


def build_report(state, elapsed: float, peak: int) -> dict:
    counts = Counter(
        {
            row["status"]: row["n"]
            for row in state.db.execute("SELECT status, COUNT(*) n FROM decisions GROUP BY status")
        }
    )
    reasons, flags, languages, sources, length_bins, domains = (
        Counter(),
        Counter(),
        Counter(),
        Counter(),
        Counter(),
        Counter(),
    )
    lengths_total, maximum = 0, 0
    model_sums, model_counts = defaultdict(float), Counter()
    for row in state.db.execute("SELECT status,reasons,flags,metrics,source FROM decisions ORDER BY seq"):
        reasons.update(json.loads(row["reasons"]))
        flags.update(json.loads(row["flags"]))
        sources[row["source"]] += 1
        if row["status"] == "kept":
            metrics = json.loads(row["metrics"])
            length = metrics["length"]
            lengths_total += length
            maximum = max(maximum, length)
            label = next((str(bound) for bound in (32, 128, 512, 2048, 8192) if length <= bound), ">8192")
            length_bins[label] += 1
            languages[metrics["language"]] += 1
            domains[metrics.get("domain", "unspecified")] += 1
            for name in ("ppl", "clip_similarity", "classifier_score", "score"):
                value = metrics.get(name)
                if isinstance(value, (int, float)):
                    model_sums[name] += value
                    model_counts[name] += 1
    total = sum(counts.values())
    parsed = total - counts["parse_failed"]
    rejected = sum(counts[k] for k in ("parse_failed", "validation_failed", "filtered", "quarantined"))
    duplicates = sum(counts[k] for k in ("exact_duplicate", "near_duplicate", "semantic_duplicate"))
    schema_valid = parsed - counts["validation_failed"]
    rules_pass = schema_valid - counts["filtered"] - counts["quarantined"]
    assert total == counts["kept"] + rejected + duplicates
    duration = max(elapsed, 1e-9)
    return {
        "read_records": total,
        "parsed_records": parsed,
        "parse_failures": counts["parse_failed"],
        "validation_failures": counts["validation_failed"],
        "status_counts": dict(counts),
        "filter_reason_hits": dict(reasons),
        "flag_hits": dict(flags),
        "exact_duplicates": counts["exact_duplicate"],
        "near_duplicates": counts["near_duplicate"],
        "semantic_duplicates": counts["semantic_duplicate"],
        "kept_records": counts["kept"],
        "rejected_records": rejected,
        "retention_ratio": counts["kept"] / total if total else 0.0,
        "length_distribution_upper_bound": dict(length_bins),
        "mean_length": lengths_total / counts["kept"] if counts["kept"] else 0,
        "max_length": maximum,
        "sources": dict(sources),
        "languages_kept": dict(languages),
        "domains_kept": dict(domains),
        "stage_counts": {
            "read": total,
            "parsed": parsed,
            "schema_valid": schema_valid,
            "rules_and_quality_pass": rules_pass,
            "exact_unique": rules_pass - counts["exact_duplicate"],
            "near_unique": rules_pass - counts["exact_duplicate"] - counts["near_duplicate"],
            "kept": counts["kept"],
        },
        "processing_seconds_cumulative": elapsed,
        "throughput_records_per_second": total / duration,
        "peak_rss_bytes_parent_and_children": peak,
        "model_metric_means_kept": {k: v / model_counts[k] for k, v in model_sums.items()},
        "conservation": {
            "input": total,
            "kept": counts["kept"],
            "rejected": rejected,
            "duplicates": duplicates,
            "balanced": True,
        },
        "definitions": {
            "read_records": "nonblank JSONL lines / array elements / Parquet rows",
            "reasons": "multi-label hits; do not sum to obtain rejected count",
            "memory": "20ms sampled summed RSS, includes children; shared pages can double count",
            "duration": "cumulative ingest/transform/commit time; excludes delivery export and idle time",
        },
    }


def write_reports(report: dict, directory) -> None:
    (directory / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    with (directory / "report.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["metric", "value"])
        for key, value in report.items():
            writer.writerow(
                [key, json.dumps(value, ensure_ascii=False) if isinstance(value, dict) else value]
            )
    markdown = ["# Data quality report", "", "| Metric | Value |", "|---|---|"]
    for key, value in report.items():
        markdown.append(f"| {key} | {json.dumps(value, ensure_ascii=False).replace('|', '&#124;')} |")
    (directory / "report.md").write_text("\n".join(markdown) + "\n", encoding="utf-8")
    sections = []
    for key, value in report.items():
        if isinstance(value, dict) and value and all(isinstance(v, (int, float)) for v in value.values()):
            top = max(value.values()) or 1
            rows = "".join(
                f"<tr><td>{html.escape(str(k))}</td><td><meter min='0' max='{top}' value='{v}'></meter> {v}</td></tr>"
                for k, v in value.items()
            )
            sections.append(f"<h2>{html.escape(key)}</h2><table>{rows}</table>")
        else:
            sections.append(
                f"<h2>{html.escape(key)}</h2><pre>{html.escape(json.dumps(value, ensure_ascii=False, indent=2))}</pre>"
            )
    page = (
        """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LLM Data Quality Report</title><style>
body{font:16px system-ui;background:#f4f7fb;color:#142536;max-width:1000px;margin:40px auto;padding:24px}
h1{color:#075985}h2{font-size:18px;margin-top:28px}table,pre{background:white;border-radius:8px;padding:16px;width:100%;box-sizing:border-box}
td{padding:6px 14px}meter{width:230px}pre{white-space:pre-wrap;overflow-wrap:anywhere}
</style><h1>LLM Data Cleaning &amp; Quality Evaluation</h1>
<p>Offline report. Reasons may overlap. Counts describe this dataset only.</p>"""
        + "".join(sections)
        + "</html>"
    )
    (directory / "report.html").write_text(page, encoding="utf-8")
