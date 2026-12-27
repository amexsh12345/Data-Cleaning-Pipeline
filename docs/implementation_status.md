# 实现与验证状态

功能实现状态与个人掌握状态独立；本文件只记录工程证据。禁止将企业6TB经验当作此项目实测。

## 阶段0：基线恢复（完成）

- 原有：main本地提交+未提交增强；远程是旧学习版且新删了旧配置。
- 新增：独立worktree、bundle/patch/工作树备份、fetch差异审计。
- 文件：docs/repository_audit.md；原35项测试原样保留。
- 验证：原目录 python -m pytest tests -q，35 passed，0 skipped。
- 限制：不能声称搜索了所有磁盘；历史临时目录权限不足不影响源码。

## 阶段1：P0实现与测试（完成）

| 功能 | 原有状态 | 修改/新增与文件 | 验证结果 | 剩余边界 |
|---|---|---|---|---|
| 读取/输出 | JSONL已有generator但下游累积列表；json.load全量 | readers.py、writers.py，JSON数组增量/Parquet批次/多文件/分片/位置与坏记录 | 三格式往返、空输入、坏JSONL/数组、28项核心集成通过 | JSONL推荐UTF-8；Parquet封装牺牲嵌套下推 |
| Schema | 原DataCleaner只检查id/text/长度 | schema.py，六种Schema、字段映射/类型/Unicode/自定义字段、清洗后二次校验 | 六Schema、冲突/类型/无效字符/路径测试通过 | 结构合格不表示内容正确 |
| 清洗 | 原normalize+关键词已实现 | cleaning.py、quality.py，HTML/正则/符号/乱码/重复/PII/规则action/领域阈值 | 长度标记、四action、多原因、HTML尾部刷新回归通过 | PII和质量分数是启发式 |
| 精确去重 | 原ID/text列表与set | deduplication.py、Coordinator、state.py，摘要索引/磁盘/first-last/重复链 | 原35项回归、两后端、五模式、跨文件/增量/代表链通过 | 内存方案仍用同一持久化日志恢复 |
| 配置/日志/报告 | YAML/logging/CLI已存在；报告含重复正文 | config.py、logging.py、cli.py、reporting.py；非法参数/路径保护、转义HTML、默认不存拒绝正文 | CLI成功/失败/dry-run、配置冲突、守恒与实际输出核对通过 | review含保留文本；日志默认仅元数据 |

## 阶段2：P1实现与测试（完成；外部硬件边界列明）

| 功能 | 原有状态 | 修改/新增与文件 | 验证结果 | 剩余边界 |
|---|---|---|---|---|
| 有界多进程/恢复/版本 | 仅教学生成器与benchmark | pipeline.py、state.py、writers.py，集中去重、事务断点、不可变分片和manifest | 单/多进程相同；提交回滚；真实kill后新进程恢复；发布前失败保旧版本；无变化复用version | 单机SQLite；恢复重扫中断文件 |
| MinHash/泄漏 | 无 | deduplication.py、evaluation.py，datasketch+字符shingle+Jaccard复核、split索引 | 中英文、短空文本、候选假阳性、恢复索引、split与标签实验通过 | LSH召回概率性，内存随代表量增长 |
| 语言/质量/复核 | 无完整指标 | quality.py、writers.py，langid/脚本回退、领域阈值、蓄水池 | 真实langid、质量阈值、复核容量与敏感日志测试通过 | 默认回退只识别脚本，非完整语言分类 |
| PPL | 无 | models.py:PerplexityScorer，mask/右padding/滑窗/token-NLL | 固定logits数值与公开小型随机GPT2 CPU真实推理通过 | 无GPU；随机权重不能评价真实质量 |
| 图像与CLIP | 无 | multimodal.py、models.py，Pillow检查/变换、CLIP批特征/缓存/阈值 | 真实图片、坏图、模糊/配对；Mock缓存归一化；公开随机CLIP CPU推理通过 | 生产模型与领域阈值需用户另行校准 |
| DuckDB/HTML | 无 | evaluation.py、scripts/sql、reporting.py | 真实SQL与离线四种报告生成，含窗口和批次时间 | 当前未启动外部数据库服务，无必要 |

## 阶段3：P2扩展实现（完成本地可验证部分；服务验收明确未完成）

| 功能 | 原有状态 | 修改/新增与文件 | 验证结果 | 尚未验证 |
|---|---|---|---|---|
| 来源 | 无 | sources.py、CLI fetch，明确版本单文件、许可声明、下载/样本限额/状态/摘要 | URL和HTTP模拟、超限、缓存篡改测试 | HF/ModelScope/Kaggle实际账号/平台网络环境未验收 |
| 音视频 | 无 | multimodal.py，PCM/FFmpeg/ffprobe/librosa适配 | 真实WAV、截断、重采样；真实静音视频、坏容器、裁剪/抽帧 | 非WAV codec和librosa路径未逐种实测 |
| Embedding/分类器 | 无 | SemanticDeduplicator、ClassifierScorer、ModelQuality | Mock精确向量/阈值；真实MiniLM benchmark | 无ANN；业务分类器效果未验证 |
| 合成 | 无 | synthesis.py，Mock/DeepSeek/本地Qwen、QA/SFT/改写/扩写/增强/视觉模板、账本与费用 | Mock端到端、限额/重试/敏感/重复、返回响应后中断复用 | 未付费调用DeepSeek、未部署Qwen/VLM；远端inflight人工核对 |
| 机器人 | 无 | 六Schema之一与examples/robotics.jsonl五类样本 | 字段/时间/动作/资源结构校验通过 | 不开发真实机器人控制 |
| 交付 | 仅本地旧JSONL | delivery.py，本地版本化与HDFS staging接口 | 本地复制/校验/幂等；HDFS命令Mock | 无真实Hadoop集群验证 |

## 阶段4：性能与质量实验

可调1万/10万/100万生成器；本地正式执行1万和10万的四读法、1/2/4/8进程、精确/规范化/MinHash/语义、质量阈值与规模RSS/吞吐对照。
早期HTMLParser尾部刷新缺陷由实验发现，原始探索结果保留，新增回归后重跑稳定代码。最终数据由benchmarks/results/2026-12-25.json及docs/benchmarks.md给出；不能外推6TB。

阶段4完成：最终21个case对应同一源码指纹。10万JSONL全量读取峰值143.30MiB，流式31.02MiB；1万端到端4进程2.506秒、8进程2.680秒，保留负优化结果。所有数字来自原始JSON，模型/合成/无效样本标签限制见benchmark文档。

## 阶段5：工程与文档

已补pyproject、双语README、配置/架构/模型/功能矩阵/发布审阅、Dockerfile、跨平台CI、合成样例与报告示例；IDE从新分支索引移除，保留本地文件与历史；个人学习文档保存在仓库外。
已从仓库目录外用全新venv安装wheel，基础依赖仅PyYAML/ijson/psutil，文本demo读取10条保留4条。
最终完整测试、benchmark指纹、wheel摘要及不可验证事项汇总见validation.md；Docker本机无命令，CI未推送不能声称已执行。

阶段5完成：最终**121 passed，0 skipped**；Ruff全部通过；新版wheel在基础依赖干净环境复验成功；报告与SQL样例已生成。原目录README的独立更新单独保留，其余基线文件和原暂存区核对一致。个人学习与面试验收文档含19类技术、原理/参数/复杂度/限制/异常/追问/独立练习，个人掌握状态统一待本人验收，没有混入公开工程。
