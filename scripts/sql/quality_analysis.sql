-- Run: data-pipeline analyze runs/demo --sql scripts/sql/quality_analysis.sql
-- Each manifest is a dataset snapshot. Summing snapshots double-counts shared data.
WITH grouped AS (
  SELECT batch, batch_time, source, metrics->>'language' AS language, metrics->>'domain' AS domain,
         count(*) AS input_records,
         count(*) FILTER (WHERE status = 'kept') AS kept,
         avg(try_cast(metrics->>'score' AS DOUBLE)) AS mean_quality,
         avg(CASE WHEN status LIKE '%duplicate' THEN 1.0 ELSE 0.0 END) AS duplicate_ratio
  FROM audit
  GROUP BY batch, batch_time, source, language, domain
)
SELECT *, kept * 1.0 / nullif(input_records, 0) AS retention,
       row_number() OVER (PARTITION BY batch ORDER BY kept DESC, source, language) AS source_rank,
       lag(mean_quality) OVER (PARTITION BY source, language, domain ORDER BY batch_time, batch) AS previous_snapshot_quality
FROM grouped
ORDER BY batch, source_rank;
