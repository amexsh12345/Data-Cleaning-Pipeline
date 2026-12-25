# 大模型多模态训练数据处理与质量治理系统

**LLM Data Cleaning & Quality Evaluation Pipeline**

这是从已有 Python 学习项目升级的可安装、可测试、可恢复的数据工程实现，用于复现预训练、SFT、图文、文档问答和机器人多模态指令数据的典型处理流程。样本均为自行构造；企业实习的数据规模与此个人项目的实测分开记录。仓库尚未选择开源许可证，不能把公开可见理解为已经授予某种开源授权。

系统已实现输入格式统一、逐行与分批读取、规则清洗、精确/MinHash/语义去重、质量指标、可选 PPL/CLIP/分类器、媒体检查、受限数据源获取、Mock/本地/API 合成、事务恢复、SQL 分析及本地/HDFS 交付接口。详见[完整功能矩阵](docs/feature_matrix.md)，其中区分了真实运行、Mock 验证和外部环境尚未验证。

```mermaid
flowchart TD
  A[JSON / JSONL / Parquet / 明确授权的数据源] --> B[Generator + 来源位置]
  B --> C[有界多进程清洗与Schema校验]
  C --> D[协调进程: 模型质量评估与全局去重]
  D --> E[(SQLite事务: 结果+指纹+断点)]
  E --> F[分片数据 / 拒绝原因 / 重复关联 / 人工复核]
  F --> G[原子发布manifest]
  G --> H[JSON / CSV / Markdown / 离线HTML]
  G --> I[DuckDB分析与标准化交付]
  J[Mock / 本地Qwen / 显式启用的DeepSeek] --> A
```

快速开始（Python 3.11–3.13）：

```powershell
python -m venv .venv
.venv/Scripts/Activate.ps1
python -m pip install -e .
python -m data_pipeline run --config configs/demo.yaml
```

Linux/macOS 使用 `source .venv/bin/activate`。核心文本功能不依赖 GPU、Torch 或音视频工具。按需要安装：

```powershell
python -m pip install -e ".[dev,columnar,quality,images]"
python -m pytest -q
python -m data_pipeline run --config configs/demo.yaml --workers 2
python -m data_pipeline analyze runs/demo --sql scripts/sql/quality_analysis.sql
python -m data_pipeline synthesize --input examples/document_qa.jsonl --output runs/synthetic
```

默认合成提供方为 Mock，费用为零；不会自动调用付费 API。使用 DeepSeek 时必须显式提供 `--provider deepseek --allow-paid`，密钥来自环境变量。图像描述/VQA 必须配合具备视觉能力的模型；Mock 只演示格式，不代表真实视觉理解。

演示读取 10 条、保留 4 条，另外包含精确重复、格式损坏、字段类型、长度、关键词与虚构邮箱等测试案例。`runs/demo/manifest.json` 指向唯一有效交付版本，重复运行不追加重复数据。HTML、JSON、CSV 和 Markdown 报告均可在本地查看。[已生成的报告](docs/report_example/report.html)使用相同合成输入。

输入示例：`{"id":"1","text":"<p>自行构造的训练文本。</p>","domain":"general"}`。输出保留自定义字段，规范化文本，并新增 `_pipeline`，记录来源、位置、原始指纹、状态、标记及质量指标。完整结构和 Parquet 的 `record_json` 封装见[格式与配置](docs/configuration.md)。

| Schema | 核心字段 | 示例 |
|---|---|---|
| 预训练 | text | examples/text.jsonl |
| SFT | messages: role/content | examples/sft.jsonl |
| 图文对 | image/text | examples/image_text.jsonl |
| 文档问答 | document/question/answer | examples/document_qa.jsonl |
| 多模态指令 | messages/resources | examples/multimodal.jsonl |
| 机器人指令 | robot_type/source/modalities/timestamp/resources/instruction/actions/environment | examples/robotics.jsonl |

配置支持 input、output、schema、filters、deduplication、workers、batch_size、logging、reporting、random_seed。配置中的路径以 YAML 所在目录为基准，CLI 路径以当前目录为基准。非法配置报错退出；处理规则变更须使用新输出目录，不能沿用旧断点。被处理的源文件必须保持不变；增量批次以新文件加入。

精确去重的磁盘方案将摘要存入 SQLite，内存方案缓存摘要索引并沿用同一持久化事务日志。支持 first/last；last 不与近似/语义模式组合。MinHash-LSH 负责候选召回，Jaccard 复核判定；近似召回存在漏检。语义去重使用公开 Embedding 和小规模精确余弦检索。语言识别可选 langid；默认轻量回退只判别中文/拉丁字母脚本，不冒充完整英文识别。

PPL 采用 token 级 NLL 聚合、attention mask、有效目标 token 计数和重叠窗口；低 PPL 不等同于高质量。代码、数学、中文与专业术语需要单独校准。CLIP 对不同语言及领域也有限制。[模型文档](docs/models.md)说明具体实现和验证边界。

真实实验运行了 1 万和 10 万条合成数据，以及 1/2/4/8 进程对照；还比较了去重方法与质量阈值。可调生成器支持 100 万条，**未把未运行规模写成已验证结果**。[原始数值](benchmarks/results/2026-12-25.json)和[分析](docs/benchmarks.md)包含运行时间、吞吐量、父子进程采样 RSS、数据字节数及误删/漏删指标。

```powershell
python benchmarks/run.py --sizes 10000 100000 --processes 1 2 4 8
python benchmarks/run.py --sizes 1000000 --generate-only
python -m ruff check src scripts benchmarks tests
```

[测试记录](docs/validation.md)区分原有 35 项回归与新增故障场景。模型或 FFmpeg 不可用时，相关测试明确跳过，不计入通过。原学习源码与示例保留在 `learning/legacy` 和兼容模块；正式入口为 `data-pipeline` 或 `python -m data_pipeline`，根目录 `main.py` 兼容旧参数。

HDFS 接口已经 Mock 验证，尚未真实集群验收；GPU、本地 Qwen/VLM、付费 DeepSeek 和各外部平台授权环境见[功能矩阵](docs/feature_matrix.md)。当前实现适合个人复现及受控单机任务；SQLite、内存近似索引、源文件重扫和全量快照导出有明确规模边界。[恢复机制](docs/architecture.md)、[实施状态](docs/implementation_status.md)及[发布审阅项](docs/release_review.md)记录剩余事项。后续路线为近似索引磁盘化、向量 ANN、真实领域数据校准及 HDFS 验收。
