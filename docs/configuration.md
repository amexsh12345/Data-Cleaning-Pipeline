# 配置、Schema与格式

实现以 `src/data_pipeline/config.py:DEFAULTS` 为唯一默认值来源；`load_config` 拒绝未知键，合并CLI覆盖并校验冲突。YAML可用JSON语法。路径与工作目录无硬编码依赖。

| 配置 | 默认/含义 | 约束 |
|---|---|---|
| input | 文件/目录字符串列表 | JSON/JSONL/Parquet；确定排序、去掉重复路径 |
| output | 输出目录 | 不能包含输入，也不能放进输入目录 |
| schema | pretrain | sft/image_text/document_qa/multimodal/robotics |
| field_mapping | source字段 → 标准字段 | 冲突值拒绝 |
| required_fields | 字段 → str/int/float/list/dict/bool | 不接受bool充当数值 |
| preserve_fields | true | 保留自定义字段，输入_pipeline字段移除 |
| unicode_form | NFKC | NFC/NFKC/NFD/NFKD |
| encoding | utf-8-sig | JSONL按行隔离编码错误；JSON数组增量转UTF-8 |
| workers / batch_size | 1 / 128 | 正整数 |
| max_pending | 2 | 每worker最多待处理批数，总量workers×max_pending |
| retries | 1 | 失败worker批次重试次数；永久异常传播并停止 |
| shard_size / output_format | 10000 / jsonl | jsonl/parquet |
| resume | true | 已有状态且为false时拒绝覆盖 |
| random_seed | 42 | uint32；MinHash和分层抽样使用 |
| logging.level/path | INFO/null | 可选滚动日志，只记元数据 |
| reporting.review_per_stratum | 10 | 按终态×语言做蓄水池抽样 |
| reporting.include_rejected_payload | false | true会让拒绝/复核文件包含文本，须按数据访问权限管理 |

filters：min_length/max_length，strip_html，collapse_whitespace，keywords，keyword_mode（substring/word），regex，max_special_ratio，max_repetition_ratio，max_garbled_ratio，max_char_run，languages，min_quality，domain_thresholds。PII/keyword/regex/quality的action分别配置为keep、mark、filter、quarantine。PII包括邮箱、中国手机号、18位身份号码模式，是启发式检测，不能证明完全脱敏。

统计先记录全部命中原因，再给出一个终态；隔离优先于普通过滤。长度默认filter，可通过length_action设为keep/mark/filter/quarantine。清洗后必填字段再次校验。质量分数是有效字符比例×(1−重复段落比例)×(1−乱码比例)。重复段落在折叠空白前检测，连续字符另有max_char_run。该分数不验证事实正确性。

deduplication：mode=none/id/raw/normalized/id_or_text/fingerprint；backend=sqlite/memory；keep=first/last；approximate；threshold；num_perm；shingle_size；min_chars；semantic；semantic_threshold；embedding_model。raw按映射后的源文本、在Unicode/HTML清洗前取摘要；normalized/fingerprint按NFKC、casefold及折叠空白后的文本取SHA-256。fingerprint目前是文本内容指纹，不是图像感知哈希。ID模式要求非空字符串或整数。只有保留样本进入索引；被规则拒绝的样本不占用代表位。跨批次顺序为既有已接受批次优先，新文件按路径排序；last按实际摄入顺序覆盖代表，不按业务时间戳排序。

quality：language_backend=heuristic/langid；ppl_model/max_ppl/ppl_window/ppl_stride；clip_model/min_clip；classifier_model/classifier_label/min_classifier；device；local_files_only；model_revision。默认不加载任何模型，local_files_only=true。CLIP仅用于image_text Schema。模型错误作为任务失败传播，不伪装为坏数据。模型threshold需要对应model，last与近似/语义组合会报错。

multimodal：validate_resources、root、image_min_size、image_max_aspect、image_min_sharpness、audio_sample_rate、max_duration。资源路径必须位于root内，拒绝绝对路径、上级跳转和逃逸的符号链接。图像处理用EXIF方向校正后的尺寸；模糊指标在最长边1024的缩略图上计算，应针对场景校准。WAV流式检查PCM；其他音频需要audio扩展、FFmpeg/ffprobe。视频会实际解码检查，不仅查看容器元数据。

JSONL空白物理行不计入记录数，其余每行计一条，包括非法JSON与类型错误。数组元素和Parquet行各计一条。记录位置为1起始物理行号/元素序号/行序号；source为文件名加路径摘要，公开报告不写绝对路径。SQLite状态中保存本地路径，用于安全恢复，应保持私有。UTF-8是推荐交换编码；JSONL逐字节行分割不适合UTF-16/UTF-32，先转换为UTF-8。

Parquet输入支持普通表结构，按PyArrow RecordBatch迭代。异构训练Schema输出使用稳定列：id:string、text:string、record_json:string、_pipeline_json:string。record_json保留完整嵌套训练记录，避免不同分片推断出不兼容类型；`delivered_records`和reader可还原封装。该选择牺牲部分嵌套列SQL下推能力；`json_extract`或转成明确业务Schema后可分析。时间/Decimal等非JSON字段需要先映射为明确的字符串/数值；当前会按非法类型隔离，不静默丢失精度。

退出码：CLI成功0，参数/依赖/文件/任务错误1，argparse语法错误2，用户中断130。`--dry-run`只校验配置与输入发现，不扫描全部内容。错误日志不输出异常携带的原始样本或密钥；开发者需要详细堆栈时可在受控环境直接调用Python API。
