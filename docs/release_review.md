# 公开前审阅与建议提交

本次只做本地开发与验证，没有执行push、修改远程分支或仓库可见性。原工作树未被重置，备份与独立worktree位置见repository_audit.md。当前改动尚未自动提交，便于按下面范围审阅。

建议提交拆分：

1. `chore: preserve learning baseline and document repository divergence`：基线审计、学习迁移、忽略IDE/输出、教学记录。
2. `feat: add packaged streaming pipeline and transactional delivery`：pyproject、reader/schema/cleaning/state/exact去重、配置/CLI/报告及兼容入口。
3. `feat: add quality, model and multimodal evaluation`：MinHash、语言、PPL/CLIP/Embedding/分类器、媒体检查、SQL。
4. `feat: add bounded acquisition, resumable synthesis and delivery adapters`：来源、Mock/DeepSeek/Qwen、机器人Schema、本地/HDFS。
5. `test: cover recovery, formats, models and process consistency`：保留原35项测试，新增故障场景及可选集成。
6. `docs: publish reproducible experiments and engineering guide`：benchmark脚本/真实结果、README、报告样例、CI/Docker与限制。

发布确认项：仓库许可证、README项目名称与经历边界表述、是否保留兼容学习目录、模型/数据来源许可、历史提交中的IDE路径和潜在个人信息、远程main分叉合并策略。移除当前IDE索引不删除历史；本次没有重写历史。外部平台适配器与本地Qwen/VLM须用用户有权访问的环境另行验收。HDFS尚未真实集群验证，GPU没有运行证据。

发布风险摘要：近似/语义阈值可能误删与漏删；PII模式不能证明完全脱敏；本地状态含输入路径和保留文本，review也含文本；模型缓存、生成数据与大量输出不得提交；增量交付为完整版本快照；单机SQLite及内存近似索引不是TB级分布式系统。实际benchmark只覆盖文档中记录的规模。

正式推送之前，需要所有者审阅具体diff、选择许可证及确认推送目标/分叉处理。此处是用户原始要求的发布门槛，不影响本地实现和验证。
