# LLM Data Cleaning & Quality Evaluation Pipeline

[中文说明](README_zh.md) · [Feature matrix](docs/feature_matrix.md) · [Validation](docs/validation.md) · [Implementation status](docs/implementation_status.md)

A local, reproducible Python system for pretraining, SFT and multimodal training-data governance. It streams inputs, standardizes schemas, records every decision, and publishes consistent dataset snapshots with offline quality reports.

The fixtures are self-authored. Enterprise internship experience motivates the workflows; enterprise data volumes are **not** personal-project benchmark results. No enterprise code, prompts, data, credentials or models are included. A repository license has not yet been selected; see [license options](docs/license_options.md).

```mermaid
flowchart LR
  A[Local JSON / JSONL / Parquet] --> B[Streaming readers + provenance]
  S[Bounded licensed source fetch] --> A
  B --> C[Bounded process workers]
  C --> D[Schema + rules + media checks]
  D --> E[Coordinator: optional PPL / CLIP / classifier]
  E --> F[Exact + MinHash + semantic dedup]
  F --> G[(SQLite transaction log + checkpoint)]
  G --> H[Immutable shards + audit + review sample]
  H --> I[Atomic manifest publication]
  I --> J[JSON / CSV / Markdown / offline HTML]
  I --> K[DuckDB SQL / local delivery / optional HDFS]
  M[Mock / local Qwen / opted-in DeepSeek] --> A
```

Implemented capabilities include streaming JSON arrays/JSONL, batched Parquet, six schemas, mapping/type checks, HTML/Unicode normalization, configurable filtering and quarantine, exact disk or memory indexes, MinHash-LSH with exact Jaccard verification, language and heuristic metrics, optional model scoring, image/audio/video tools, resumable synthesis, split-leakage checks, SQL analysis and delivery. The [matrix](docs/feature_matrix.md) distinguishes implementation from live-service verification.

Install with Python 3.11–3.13:

```bash
python -m venv .venv
# Windows PowerShell: .venv/Scripts/Activate.ps1
# Linux/macOS: source .venv/bin/activate
python -m pip install -e .
```

The base install needs no Torch, GPU, FFmpeg, Arrow or database service. Optional groups are independent:

```bash
python -m pip install -e ".[dev,columnar,quality,images]"
# Models: python -m pip install -e ".[models]"
# Other compressed audio: python -m pip install -e ".[audio]"
```

A five-minute demonstration:

```bash
python -m data_pipeline run --config configs/demo.yaml
python -m data_pipeline run --config configs/demo.yaml --workers 2
python -m data_pipeline run --config configs/demo.yaml --dry-run
python -m data_pipeline synthesize --input examples/document_qa.jsonl --output runs/synthetic --provider mock
```

Read `runs/demo/manifest.json` to find the published shards and reports. Repeating an unchanged run preserves its version and content. A successful demo reads 10 records and retains 4; invalid JSON, wrong types, short text, keywords, PII and duplicates exercise the rejection paths. [Committed report examples](docs/report_example/report.html) are generated from these synthetic fixtures.

Input and output retain custom metadata:

```json
{"id":"example-1","text":"  <p>A synthetic training example.</p>  ","domain":"general"}
```

```json
{"id":"example-1","text":"A synthetic training example.","domain":"general","_pipeline":{"source":"input.jsonl-<digest>","position":1,"status":"kept","raw_hash":"<sha256>","metrics":{"length":29}}}
```

The output above is abbreviated. Real metadata also records UID, flags, quality features and duplicate links. Rejected payloads are excluded by default; retained and human-review files contain dataset content and must be handled accordingly.

| Schema | Required fields | Fixture |
|---|---|---|
| pretrain | text | examples/text.jsonl |
| sft | messages with role/content and an assistant answer | examples/sft.jsonl |
| image_text | image, text | examples/image_text.jsonl |
| document_qa | document, question, answer | examples/document_qa.jsonl |
| multimodal | messages, resources | examples/multimodal.jsonl |
| robotics | robot_type, source, modalities, timestamp, resources, instruction, actions, environment | examples/robotics.jsonl |

Generate small geometric/silent assets with `python scripts/create_demo_assets.py` after installing images extras. Video generation additionally requires FFmpeg on PATH. This project annotates robotics data; it does not operate hardware.

Configuration paths are relative to the YAML file. CLI overrides are relative to the current directory. `--input`, `--output`, `--workers`, `--batch-size`, `--shard-size`, `--schema` and `--random-seed` override YAML. Unknown keys and incompatible settings fail. See [configuration and formats](docs/configuration.md) for the complete contract and Parquet representation.

Exact dedup stores SHA-256 fingerprints rather than raw texts in its index. Policies include ID, raw text, normalized text, combined ID/text and first/last retention. Only accepted representatives participate. MinHash candidate recall is probabilistic; exact Jaccard verification removes false positive candidates. Semantic retrieval uses a public Sentence Transformers encoder and exact cosine search for small datasets. Thresholds need labeled, domain-specific evaluation.

PPL uses causal language-model logits, right padding with attention masks, overlapping windows and token-weighted negative log likelihood. Low PPL is not a universal quality label. CLIP uses normalized image/text features, local model loading and content-keyed feature caches. See [model limitations and validation](docs/models.md).

SQL and delivery examples:

```bash
python -m data_pipeline analyze runs/demo --sql scripts/sql/quality_analysis.sql
python -m data_pipeline deliver --output runs/demo --destination runs/local-delivery
python -m data_pipeline deliver --output runs/demo --destination hdfs://example-cluster/datasets --hdfs --dry-run
python -m data_pipeline leakage examples/text.jsonl --output runs/leakage.json
```

The SQL command requires `columnar` extras. HDFS is tested through a simulated command runner; no real Hadoop cluster has been validated. [Recovery and delivery semantics](docs/architecture.md) explain append-only source versions, transactional checkpoints and manifest-based consumption.

Run tests and reproducible benchmarks:

```bash
python -m pip install -e ".[dev,columnar,quality,images]"
python -m pytest -q
python -m ruff check src scripts benchmarks tests
python benchmarks/run.py --sizes 10000 100000 --processes 1 2 4 8
python benchmarks/run.py --sizes 1000000 --generate-only
```

Model and FFmpeg tests explicitly skip when their dependencies or local weights are unavailable; skipped tests are never counted as passed. The local full validation includes the separately downloaded public smoke models and FFmpeg. Exact outcomes, versions and commands are in [validation](docs/validation.md). [Benchmark evidence](benchmarks/results/2026-12-25.json) contains actual timings, sampled parent/child RSS and labeled precision/recall/F1. [Analysis](docs/benchmarks.md) records the measured tradeoffs and the exploratory bug found by the first run. Million-row generation support does not imply a million-row or 6TB processing benchmark.

Known operational limits: a single coordinator and SQLite journal; source files must be immutable; JSON array corruption aborts publication; resume rescans an interrupted source; optional MinHash and semantic indexes grow with representatives; Parquet output uses a stable JSON payload envelope for heterogeneous schemas; filesystem atomicity assumes a local supported filesystem and does not prove power-loss safety on every device. Paid API requests require `--allow-paid`. External platform downloads and local Qwen/VLM deployments require their own access and model validation.

Future work: disk-backed approximate indexes, ANN evaluation at larger scales, model/domain calibration with licensed corpora, and a real HDFS staging-cluster acceptance run. See [release review](docs/release_review.md) before any public push.
