# 本地交付索引

本次完成可安装工程、P0/P1与P2本地模块、测试、真实实验和文档；外部服务及硬件未验证项单独列出。没有执行Git提交或push，没有改变仓库可见性，没有调用付费API，没有选择许可证。

| 交付项 | 内容与证据 |
|---|---|
| 版本差异 | 本地main基线2a3913f、fetch后远程main为8739768；双方各一个独立提交。原35项测试真实存在并重新通过；详见[审计](repository_audit.md) |
| 开发位置 | 独立worktree Data-Cleaning-Pipeline-engineering；分支engineering/llm-data-platform |
| 功能矩阵 | [feature_matrix.md](feature_matrix.md)逐项区分实现、真实运行、Mock和未验证 |
| 完整源码 | src/data_pipeline约3154行正式模块；另含tests/configs/examples/scripts/benchmarks及兼容学习历史 |
| 测试 | 原35项；最终121 passed、0 failed、0 skipped；[验证](validation.md)、[机器可读汇总](validation/summary.json) |
| 安装复现 | wheel在新venv、仓库外执行，确认来自site-packages，未安装Torch/PyArrow也能处理demo |
| 真实实验 | 21个case，1万/10万与1/2/4/8进程；[原始JSON](../benchmarks/results/2026-12-25.json)、[分析](benchmarks.md) |
| 报告示例 | [HTML](report_example/report.html)、[JSON](report_example/report.json)、[CSV](report_example/report.csv)、[Markdown](report_example/report.md)、[SQL分析](report_example/sql_analysis.json) |
| 使用文档 | [中文README](../README_zh.md)、[英文README](../README.md)、[配置](configuration.md)、[恢复机制](architecture.md)、[模型](models.md)、[阶段状态](implementation_status.md) |
| 提交拆分 | [release_review.md](release_review.md)中的六组建议；当前内容尚未提交，新增文件可通过git diff查看 |
| 公开前确认 | 许可证、远程分叉整合与推送方式、历史IDE/个人信息、发布范围和外部依赖验收 |

```powershell
python -m pip install -e ".[dev,columnar,quality,images]"
python -m data_pipeline run --config configs/demo.yaml
python -m data_pipeline analyze runs/demo --sql scripts/sql/quality_analysis.sql
python -m data_pipeline synthesize --input examples/document_qa.jsonl --output runs/synthetic
python -m pytest -q
```

模型/FFmpeg完整测试设置见validation.md；精简环境的跳过项不能算作本机121通过的同等结果。开发目录已经有包含可选依赖的.venv，直接用.venv/Scripts/python.exe运行即可。

关键实测：10万JSONL全量读取峰值143.30MiB，流式31.02MiB；1万端到端4进程2.506秒、8进程2.680秒，8进程本次出现负优化且RSS更高。单次合成数据实验有测量噪声和标签边界，不能外推企业6TB。

保护结果：原暂存区保持不变；原目录README出现最初备份之后的独立更新，已另行保存，没有被新版README覆盖；其余已备份文件保持一致。原始备份、工具、权重、生成数据、原始测试记录及个人学习文档在本地保留，不纳入源码交付包。

尚未真实验收：GPU、HDFS集群、付费DeepSeek、本地Qwen/VLM、外部平台授权环境、Docker执行、远程CI以及非WAV全部codec。相关实现与Mock/接口测试已交付；本地通过不代表这些外部系统已经验证。
