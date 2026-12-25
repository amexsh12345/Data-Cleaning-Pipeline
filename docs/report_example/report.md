# Data quality report

| Metric | Value |
|---|---|
| read_records | 10 |
| parsed_records | 9 |
| parse_failures | 1 |
| validation_failures | 1 |
| status_counts | {"exact_duplicate": 1, "filtered": 2, "kept": 4, "parse_failed": 1, "quarantined": 1, "validation_failed": 1} |
| filter_reason_hits | {"exact_duplicate": 1, "keyword": 1, "pii": 1, "length": 1, "type:text": 1, "invalid_encoding_or_json": 1} |
| flag_hits | {"keyword": 1, "pii": 1, "length": 1} |
| exact_duplicates | 1 |
| near_duplicates | 0 |
| semantic_duplicates | 0 |
| kept_records | 4 |
| rejected_records | 5 |
| retention_ratio | 0.4 |
| length_distribution_upper_bound | {"128": 3, "32": 1} |
| mean_length | 65.0 |
| max_length | 79 |
| sources | {"text.jsonl-b6b6438757b7": 10} |
| languages_kept | {"latin": 3, "zh": 1} |
| domains_kept | {"engineering": 1, "general": 1, "unspecified": 2} |
| stage_counts | {"read": 10, "parsed": 9, "schema_valid": 8, "rules_and_quality_pass": 5, "exact_unique": 4, "near_unique": 4, "kept": 4} |
| processing_seconds_cumulative | 0.0027878999935637694 |
| throughput_records_per_second | 3586.929238167188 |
| peak_rss_bytes_parent_and_children | 31371264 |
| model_metric_means_kept | {"score": 0.8694937842602618} |
| conservation | {"input": 10, "kept": 4, "rejected": 5, "duplicates": 1, "balanced": true} |
| definitions | {"read_records": "nonblank JSONL lines / array elements / Parquet rows", "reasons": "multi-label hits; do not sum to obtain rejected count", "memory": "20ms sampled summed RSS, includes children; shared pages can double count", "duration": "cumulative ingest/transform/commit time; excludes delivery export and idle time"} |
