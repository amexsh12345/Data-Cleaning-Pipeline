# 仓库与版本核查

核查日期：2026-12-25；没有执行 reset --hard、clean、push、远程分支删除或可见性变更。

| 项目 | 证据 |
|---|---|
| 原工作目录 | `D:/工作/Data-Cleaning-Pipeline` |
| remote | `https://github.com/amexsh12345/Data-Cleaning-Pipeline.git` |
| 原分支 | main；本地 HEAD `2a3913f`，feat: complete configurable data cleaning CLI |
| fetch 前引用 | origin/main `6882dc6` |
| fetch 后引用 | origin/main `8739768`，Delete config/config.ymal |
| 分叉 | 本地 main 有一个独立提交，远程 main 有一个独立提交 |
| 真实本地测试 | tests/test_cleaning.py、test_json_io.py、test_pipeline.py；重新执行 **35 passed in 0.39s** |
| 本地已有能力 | argparse、YAML、logging、JSONL generator、schema/长度校验、ID/文本去重、关键词过滤、report |
| 尚存问题 | reader 下游累计列表、报告保存重复原文、旧教学和IDE文件混杂、无事务恢复 |

备份位于原仓库外 `D:/工作/Data-Cleaning-Pipeline-private/baseline-20261225/`：
repository.bundle（fetch后的全部分支）、staged.patch、unstaged.patch、status.txt、working-tree快照、pytest.xml。
原工作树及原暂存区未修改。忽略文件 `.venv`、日志、缓存、benchmark生成数据未拷进公开工程。
`data/day16_benchmark.jsonl` 是忽略的生成数据；未发现被忽略的核心源码。
若干历史 pytest 临时目录权限不足；未修改ACL，不把这些目录当源码。

在 D:/工作、C:/Users/lxc/PycharmProjects、source、Desktop、Documents 的文件索引中查找核心测试及项目名称，
没有发现比上述工作树更完整的同项目副本（其他项目依赖库中有同名测试，未作为本项目代码）。
这不是整台磁盘穷尽搜索的声明。

独立 worktree：`D:/工作/Data-Cleaning-Pipeline-engineering`，分支 `engineering/llm-data-platform`，
从本地较完整 HEAD 建立，再复制已备份的未提交源码和测试。旧代码保留为兼容入口；教学文件移入 learning/legacy。
远程新增提交只删除旧拼写配置，对新configs方案没有业务冲突；没有在原工作树自动merge。

公开前请审阅：旧Git历史可能仍有IDE路径/个人信息，移除当前索引不代表重写历史；许可证尚未选定。

最终保护核对：原目录README.md在最初快照之后出现了独立更新；本次工程操作未写入该原路径，未覆盖或自动合并此更新。
已另存private/original-readme-later-update-preserved.md。其余已备份文件及原暂存区分别逐项核对；最终summary记录实际结果。
不能将“未覆盖原目录”误写成“原目录在整个期间绝无任何独立变化”。
