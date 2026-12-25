# 本地验证记录

验证日期：2026-12-25；Windows 10.0.19045，Intel Core i7-11800H，16逻辑CPU，Python 3.13.5。完整依赖版本在[environment.txt](validation/environment.txt)。本次没有推送GitHub。

| 验证 | 实际结果 |
|---|---|
| 原有测试重新运行 | **35 passed in 0.39s**，原三份测试文件与基线快照逐字节一致 |
| 最终完整回归 | **121 passed in 17.59s，0 failed，0 errors，0 skipped** |
| Ruff | `python -m ruff check src scripts benchmarks tests`，全部通过 |
| 真实中断恢复 | 杀死已提交部分批次的CLI进程，换新进程/双worker恢复；12000个ID顺序、唯一性和完整性一致 |
| 发布前故障 | 新状态已提交但manifest未更新时，旧版本仍可消费；重启重建正确快照 |
| 单进程/多进程 | 业务输出、顺序、重复关联及主要统计一致 |
| 公开小模型CPU | GPT2/CLIP真实加载和forward；精确token-NLL与padding数值测试通过；缓存测试通过 |
| FFmpeg/ffprobe | 真实静音视频probe/完整解码/抽帧/裁剪、WAV重采样、损坏媒体失败测试通过 |
| DuckDB / Parquet | 真实SQL、窗口函数、三格式输入和Parquet往返通过 |
| Mock合成 | 默认零费用；敏感/重复/结构/重试/预算/中断恢复和响应复用测试通过 |
| 基础wheel安装 | 全新venv、离开仓库目录，仅安装wheel与PyYAML/ijson/psutil；确认从site-packages加载，无Torch与PyArrow，demo读取10条保留4条 |
| 本地交付 | 10个manifest artifact实际复制、摘要核验、重复交付幂等通过 |

结构化结果：[summary.json](validation/summary.json)；[JUnit XML](validation/pytest.xml)。原始XML存于仓库外private目录，公开副本只将机器hostname替换为local-validation-host，测试数量、名称、耗时和通过状态未改动。最终wheel SHA-256也记录在summary中。

本机完整测试命令等价于：

```powershell
python -m pip install -e ".[dev,columnar,quality,images,models]"
python scripts/download_smoke_models.py --destination models/smoke
$env:PIPELINE_TEST_GPT2=(Resolve-Path models/smoke/tiny-random-GPT2LMHeadModel)
$env:PIPELINE_TEST_CLIP=(Resolve-Path models/smoke/tiny-random-CLIPModel)
# FFmpeg/ffprobe需在PATH；本机使用仓库外portable工具，没有修改系统PATH。
python -m pytest -q --basetemp .pytest-tmp-dedicated --junitxml test-results.xml
python -m ruff check src scripts benchmarks tests
```

basetemp必须是专用可丢弃目录，pytest可能清理它。未安装可选模块/权重/FFmpeg时的skip会明确列出，不得将这里121通过的完整环境结果套用于精简环境。

额外真实pipeline smoke：公开随机GPT2对两条自编中英文文本评分并入报告，平均PPL约1030.6047；公开随机CLIP对自造棋盘格与caption评分，余弦约−0.01678。它们只证明接口和报告链路，不证明语义筛选有效。旧GPT2 checkpoint包含新版Transformers未使用的attn.masked_bias缓冲项，库输出UNEXPECTED提示；forward及数值一致性测试通过。业务模型、阈值与语料需要另行校准。

性能正式执行21个case：1万/10万读法和端到端规模、1/2/4/8进程、2000条三种去重、120条真实MiniLM语义检索、1万条质量阈值。原始数值和同一源码指纹见[benchmark JSON](../benchmarks/results/2026-12-25.json)，表格与负结果分析见[benchmarks.md](benchmarks.md)。本轮没有100万条处理、TB级或真实企业数据实验。

保护核对：原暂存区patch未改变；最初备份的文件中只有原目录README出现独立更新，已经另外备份且未覆盖；其他基线文件一致。因此最终unstaged patch因README不同，不宣称原目录在整个期间绝对未发生变化。见[仓库审计](repository_audit.md)。

尚未验证：GPU（本机Torch为CPU构建）、真实HDFS集群、付费DeepSeek、本地Qwen/VLM部署、各外部平台授权下载环境、非WAV全部codec、Docker执行（本机没有docker命令）、远程CI（本次未推送）。已提供真实实现、配置/接口、Mock与使用说明；这些项不计入真实外部服务验收通过。

Git空白检查另有三处来自原样保留的学习脚本/原测试的历史提示（main_v1.py尾部空行、test_cleaning.py空白行尾空格、test_json_io.py尾部空行）；没有为消除格式提示而改写原测试。它们不属于功能测试失败，Ruff正式模块与全部121项测试通过。
