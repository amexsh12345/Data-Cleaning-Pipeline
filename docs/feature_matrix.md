# 功能矩阵

“已实现”表示有真实代码与可调用路径；“验证”区分本机真实执行、受控Mock和未连接的外部环境。原35项测试保留，新增覆盖见tests及validation.md。

| 层级 / 功能 | 文件与入口 | 验证与边界 |
|---|---|---|
| P0 JSON数组/JSONL/Parquet、本地目录、多文件、batch、位置 | readers.py:discover/read_records/batches | 三种格式与Parquet封装往返测试；坏JSONL隔离，坏数组终止 |
| P0 Schema映射、重命名、必填、类型、空值、Unicode、自定义字段 | schema.py:validate_record/normalize | 六种Schema、字段冲突、bool数值混用、NaN、无效Unicode与路径测试 |
| P0 六种训练Schema | schema.py:FIELDS；examples/*.jsonl | 预训练/SFT/图文/文档QA/多模态/机器人示例与验证 |
| P0 清洗、长度、HTML、特殊符号、乱码、重复字符/段落 | cleaning.py:transform/clean_text；quality.py:features | HTML尾部刷新回归、长度边界、重复、领域阈值测试 |
| P0 正则/关键词/PII、keep/mark/filter/quarantine | config.py；cleaning.py | 四种action、单条多原因、日志不输出正文测试；启发式PII不保证完全脱敏 |
| P0 ID/原文/规范化/文本指纹、first/last、关联 | deduplication.py:exact_keys；pipeline.py:Coordinator | 模式差异、跨文件/增量、代表链测试；fingerprint为文本SHA-256 |
| P0 内存与磁盘去重 | state.py；Coordinator | 两种后端同结果；内存只缓存摘要，持久化日志仍使用SQLite |
| P0 YAML、CLI覆盖、路径、冲突和退出码 | config.py；cli.py；logging.py | CLI成功/失败/dry-run/非法参数、路径冲突测试 |
| P0 JSON/CSV/Markdown报告及计数守恒 | reporting.py；writers.py | 空输入、实际分片数、拒绝与重复计数核对 |
| P1 Generator/Iterator、PyArrow批读取、有界多进程、顺序 | readers.py；ordered_transform | 单/多进程一致、真实1/2/4/8进程benchmark |
| P1 分片、增量、版本、checkpoint、失败重试 | state.py；pipeline.py；writers.py | 批次回滚、提交后故障、真实kill后新进程恢复、发布失败、重复运行版本复用 |
| P1 MinHash-LSH、中文/英文字符shingles、num_perm、Jaccard、代表组 | deduplication.py:MinHashDeduplicator | 成熟datasketch库；候选假阳性复核、短空文本、恢复索引、标签实验；有召回漏检 |
| P1 train/validation/test泄漏检查 | evaluation.py:split_leakage；CLI leakage | 分split索引避免同split掩盖；输出代表关联而非穷尽所有重复对 |
| P1 语言/有效字符/重复/符号、领域阈值、分层复核 | quality.py；reporting.py；writers.py | heuristic脚本回退与真实langid、领域阈值、reservoir抽样测试 |
| P1 PPL批处理、mask/padding/有效token、滑窗/NLL、CPU/GPU接口 | models.py:PerplexityScorer/ModelQuality | 受控logits精确数值测试+公开随机小模型CPU真实推理；GPU无硬件未运行 |
| P1 图像解码/损坏/分辨率/比例/缩放/裁剪/格式/EXIF/模糊/配对 | multimodal.py:inspect_image/transform_image/validate_resources | Pillow真实图片、坏图、尺寸、模糊、配对缺失；EXIF由ImageOps校正 |
| P1 CLIP公开模型、归一化、batch、模型本地缓存/特征缓存、阈值复核 | models.py:CLIPScorer/ModelQuality | Mock归一化/持久化缓存+公开随机CLIP CPU推理；随机权重不验证语义质量 |
| P1 DuckDB、Parquet直接查询、来源/领域/留存/重复/分组、批次/窗口函数 | evaluation.py:analyze_outputs；scripts/sql | 真实DuckDB执行与集成测试；Parquet视图及JSON指标查询 |
| P1 无外部服务的HTML报告 | reporting.py:write_reports | 自包含HTML/CSS/meter、转义数据，含阶段/原因/长度/来源/语言/去重/速度/内存/模型均值 |
| P2 HF Datasets / ModelScope / 授权API / 可选Kaggle | sources.py:fetch_source；CLI fetch | 单个明确版本JSON/JSONL/Parquet文件、许可声明、限行/限字节、SHA与状态；HTTP适配器Mock验证，未凭空声称外部账号/平台实连通过 |
| P2 音频采样率/声道/时长/静音/损坏/转换 | multimodal.py:inspect_audio/convert_audio | PCM WAV真实检查、截断检测、FFmpeg真实重采样；非WAV librosa适配代码未在所有codec上验收 |
| P2 视频时长/分辨率/fps/损坏/抽帧/裁剪、资源引用 | multimodal.py | FFmpeg/ffprobe真实静音视频检查、坏容器、抽帧和裁剪 |
| P2 Embedding语义去重、精确向量检索、阈值 | SemanticDeduplicator | Mock向量数值与真实all-MiniLM-L6-v2小样本benchmark；O(Nd)搜索，无ANN宣称 |
| P2 分类器质量评分 | ClassifierScorer；ModelQuality | API/阈值Hook Mock验证；未下载业务训练分类器，不宣称领域有效 |
| P2 DeepSeek / 本地Qwen / Mock统一接口与模板 | synthesis.py | Mock真实运行、API付费保护与重试Mock；无付费调用；本地Qwen/VLM未部署 |
| P2 QA/SFT/扩写改写、图像描述/VQA、结构输出、语言/敏感/重复筛选 | synthesis.py:PROMPTS/generate_file | Mock任务流程；视觉任务强制capability；Mock视觉文本不是视觉理解结论 |
| P2 请求限流、超时、重试、预算、token/费用、断点续生成 | synthesis.py | 超时重试、请求预算、已保存响应复用、重复生成、合成中断恢复测试；远端inflight需人工核对 |
| P2 机器人多模态数据 | schema.py；examples/robotics.jsonl | 五类演示，机器人类型/来源/模态/时间/资源/动作校验；不控制真实机器人 |
| P2 本地导出及HDFS接口 | delivery.py | 本地真实复制、摘要/篡改、幂等测试；HDFS命令Mock，无真实集群验证 |
| 实验 数据生成、读法/进程/去重/阈值/内存与吞吐对照 | benchmarks/run.py；results/*.json | 真实1万与10万；语义120条、其他去重2000条；100万生成器可调但没有100万处理实测 |
| 工程 安装、Docker、CI、文档、学习历史 | pyproject.toml、Dockerfile、.github、docs、learning | 本地安装与测试证据；CI配置待远程运行，Docker未运行时明确记录 |

公开模型的质量解释、平台接口随版本变化的风险、许可与正式发布事项分别见models.md、configuration.md和release_review.md。外部未验证项不计入“真实集成通过”。
