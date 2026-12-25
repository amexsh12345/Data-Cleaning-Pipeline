# 执行、恢复与交付语义

`readers.read_records → batches → pipeline.ordered_transform → cleaning.transform_batch → Coordinator.commit → export_snapshot`是正式调用链。根main.py只提供新CLI分发与旧参数兼容。原学习CLI实现保存在learning/legacy/main_v1.py。

读取器为生成器。JSONL每次读取一行，JSON数组经ijson增量解码，Parquet按batch_size生成RecordBatch。来源与1起始位置随Record传递。JSONL的坏编码/坏JSON可隔离；非对象属于Schema失败。损坏JSON数组无法可靠重新同步元素边界，因此终止任务，不发布半个数组。

纯记录变换在单进程或spawn进程池执行。队列最多workers×max_pending个batch，每batch最多batch_size条；按提交顺序等待结果，慢批次可能阻塞后续批次，但业务顺序与单进程一致。worker不写状态、不决定全局去重。失败批次按retries重试，永久失败/进程池损坏传播到调用方。协调进程集中运行可选模型与全局去重，解决跨进程代表冲突。模型推理不在每个worker重复加载。

SQLite状态包含sources、decisions、exact_keys、meta。每个批次在一个事务中写入：

1. 每条记录的终态、原因、原始摘要、质量指标及代表关联；
2. 保留样本的完整规范化记录；拒绝样本默认不存正文；
3. 精确摘要索引及last策略的旧代表重定向；
4. 来源的已提交位置及累计处理时间。

事务失败则以上一起回滚，当前进程停止。恢复时重建内存索引；不能继续使用发生回滚的临时内存索引。MinHash/语义索引从已保留样本重建，故重启开销与保留规模相关。内存exact方案也保留同一SQLite事务日志以支持恢复，区别在查询是否使用内存摘要缓存。磁盘方案不把全部文本或摘要键缓存到Python字典。

恢复先校验配置指纹和源文件SHA-256。同一路径内容变化会拒绝继续；使用新输出目录表达新的数据版本。增量处理追加新文件，已完成且校验一致的文件跳过。中断文件重新扫描，只处理位置大于checkpoint的记录；这是正确性优先的实现，未承诺O(1)随机定位。行号含空行间隔，不影响checkpoint。文件结束时再次计算摘要，发现运行中修改则终止发布。

`decisions`的唯一UID为source:position。exact只索引保留代表，重复输出记录指向最终保留代表。first按摄入顺序保留首条；last删除被替换代表的键，将旧重复链的representative重定向新代表。last只适用于精确去重，不在本版本与近似/语义组合。

输出采用完整快照。先在`deliveries/<version>/`写完所有分片、拒绝记录、重复关联、audit、review及四种报告，逐文件同步并计算摘要，最后以`os.replace`发布manifest.json。消费者必须只读manifest中列出的文件，不应glob全部deliveries目录。manifest指针更新前失败，旧版本仍然有效；恢复后从事务日志重新构建快照。相同状态重复运行校验已发布文件摘要后复用version，避免无变化重复交付。新增数据发布新快照，历史记录在新快照中仍各出现一次；这不是只含新增行的CDC增量文件。

`input = kept + rejected + exact_duplicate + near_duplicate + semantic_duplicate`始终校验。parsed排除JSON解析失败；validation包括初次与清洗后字段校验；filtered/quarantined为规则、资源或模型阈值的终态。原因允许多标签，不能将各原因次数相加当作拒绝数。报告仅从已提交decisions聚合，并核对实际写出行数。阶段流量是按这些终态反推的逻辑筛选层级，不表示worker和模型推理的独立计时剖面。

`.run.lock`使用操作系统文件锁，单输出目录只能有一个协调者；进程死亡自动释放锁。Windows通过msvcrt，POSIX通过flock。SQLite WAL + synchronous=FULL、文件fsync和原子替换针对本地文件系统；没有验证所有网络挂载、断电硬件和目录同步行为。不要把此实现解释为分布式Exactly Once系统。

本地交付校验清单中的摘要，复制到临时版本目录，再rename；相同版本重入验证内容并返回already_delivered。HDFS方案使用mkdir/put/staging/mv并且不覆盖已有远程文件；真实环境的认证、配额、跨目录原子性、校验和与重试恢复仍需集群验收。Mock测试只证明命令构造与异常传播。

资源边界：核心队列内存约O(workers×max_pending×batch_size×记录大小)；SQLite磁盘O(输入/输出记录数)，报告按来源/语言/原因/长度桶聚合；JSONL输出不积累整个分片。Parquet输出缓冲一个shard_size范围，需按单条大小降低参数。MinHash保存代表签名及shingle集合，语义检索保存代表向量，二者均随保留量增长。本版本没有磁盘LSH、分布式调度或ANN后端；对这些模式须先做规模预算。

合成使用独立SQLite请求账本。请求发出前写inflight，返回后先保存响应及usage，再校验并提交生成样本。响应已保存但样本未入库时复用响应。付费请求若只留下inflight，默认拒绝自动重试，需核对服务端用量后显式选择retry_ambiguous；超时失败即使没返回usage也可能收费。费用是用户提供单价的估算，不是账单。输出文件在恢复后由已接受结果重建；generation_report中的摘要可检查一致性。
