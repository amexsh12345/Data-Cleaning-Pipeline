# 大模型训练数据清洗与质量治理

把来源和字段不一致的训练样本整理为可追溯的数据分片。面对坏行、重复样本和中途失败，处理结果需要回答三个问题：哪些记录留下了，其他记录为什么被拒绝，重启后会不会漏掉或重复交付。

[最小配置](configs/demo.yaml) · [输入样本](examples/text.jsonl) · [示例报告](docs/report_example/report.md) · [实现清单](docs/feature_matrix.md) · [测试代码](tests/) · [性能实验](docs/benchmarks.md)

## 五分钟复现

在仓库根目录使用 Python 3.11–3.13。基础示例只用自编数据、CPU 和本地文件系统。

```bash
python -m venv .venv
# PowerShell 用 .\.venv\Scripts\Activate.ps1 激活
# Linux 或 macOS 用 source .venv/bin/activate 激活
python -m pip install -e .
python -m data_pipeline run --config configs/demo.yaml --workers 2
```

终端会输出统计 JSON。打开 `runs/demo/manifest.json`，按 `shards` 找数据，按 `report` 找对应版本的报告。同目录的 `audit.jsonl` 含全部决策，`duplicates.jsonl` 给出去重关联，`rejected.jsonl` 记录拒绝原因。不要把旧版本目录一起读入。

### 一条样本与一个重复项

输入的第一行来自 [text.jsonl](examples/text.jsonl)。

```json
{"id":"demo-01","text":"<p>Reliable data processing needs explicit validation and traceable decisions.</p>","source":"self-authored","domain":"engineering","split":"train"}
```

下面摘录第一条输出的部分字段。第二行的文本在清洗后与第一行一致，默认保留第一行。

```json
{"id":"demo-01","text":"Reliable data processing needs explicit validation and traceable decisions.","_pipeline":{"position":1,"status":"kept"}}
```

| 读取的非空行 | 解析失败 | 结构错误 | 规则过滤 | 隔离 | 精确重复 | 保留 | 留存率 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 1 | 1 | 2 | 1 | 1 | 4 | 40% |

保留 4 条，按每片 3 条写成 2 片。每条记录只有一个最终状态，但可能命中多个原因。留存率使用全部非空输入作分母。这组样本刻意包含失败案例，40% 不能用于估计生产数据质量。

## 处理顺序与恢复

1. [读取](src/data_pipeline/readers.py)按路径排序发现文件。JSONL 逐行、JSON 数组增量解析、Parquet 分批读取。JSONL 跳过空行，保留从 1 开始的物理行号。损坏的 JSON 数组会阻止发布。
2. [校验](src/data_pipeline/schema.py)和[清洗](src/data_pipeline/cleaning.py)处理字段映射、类型、Unicode、HTML、长度及敏感词。默认 `substring` 适合连续中文，可能把 `badge` 中的 `bad` 也命中。`word` 使用正则词边界，不做中文分词。
3. [协调进程](src/data_pipeline/pipeline.py)按提交顺序取回处理批次，待取回批次数最多为 `workers × max_pending`。可选的模型评分完成后，仅处于 `kept` 状态的记录进入[去重](src/data_pipeline/deduplication.py)。`mark` 会放行样本并参与去重。默认按规范化文本保留首条，按 ID 去重需显式配置。
4. [SQLite](src/data_pipeline/state.py)按批次提交决策、去重键和读取位置。重启时校验配置和源文件摘要，从头扫描未完成文件并跳过已提交位置。输入文件要保持不变，修改规则或替换源文件请改用新输出目录。
5. [发布](src/data_pipeline/writers.py)先写分片与报告，再原子替换清单。重复运行相同输入和配置时会核对已有产物并复用快照。单机文件锁和单写入者限定了扩展能力，索引与单条大记录仍可能占用较多内存。

## 测试与验证范围

```bash
python -m pip install -e ".[dev,columnar,quality,images]"
python -m pytest -q -rs
python -m ruff check src scripts benchmarks tests
```

Windows 如遇默认临时目录权限问题，可给 pytest 指定一个全新、可丢弃的 `--basetemp` 目录。完整复测需再安装 `.[models]`，配置 FFmpeg 和 ffprobe，并按[验证说明](docs/validation.md)显式下载两个固定版本的公开随机小模型，设置 `PIPELINE_TEST_GPT2`、`PIPELINE_TEST_CLIP`。跳过的用例单独统计。

| 证据层级 | 覆盖范围 |
|---|---|
| 完整本地回归 | Windows、Python 3.13.5、FFmpeg 6.0、CPU 模型测试环境通过 135 项，含原 121 项及 [14 项新增回归](tests/test_audit_regressions.py)。最初 35 项已计入 121 项。历史测试记录保留原日期和计数 |
| 实际运行 | 多进程顺序、跨文件去重、12,000 条模拟数据进程中断恢复、Parquet 往返、图片及音视频处理、DuckDB。历史性能实验最大 10 万条合成样本 |
| 受控验证 | GPT-2 与 CLIP 随机小模型只验证前向、数值路径和缓存。数据平台下载、HDFS 和合成服务使用模拟响应或命令测试 |
| 尚未验证 | 业务语料的最佳阈值与实际收益、真实集群和付费接口、生产级吞吐。MinHash-LSH 可能漏召回，Jaccard 只复核已召回候选 |

## 数据安全与使用限制

样例为自行构造。状态库包含路径和保留样本，复核文件、日志及导出结果需单独管理。不要提交私有数据、权重、真实凭据或运行目录。代码使用范围见[许可说明](docs/license_options.md)。
