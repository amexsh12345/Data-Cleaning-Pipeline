"""Render benchmark tables directly from recorded evidence; never invent results."""

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=Path("benchmarks/results/2026-12-25.json"))
    parser.add_argument("--output", type=Path, default=Path("docs/benchmarks.md"))
    args = parser.parse_args()
    data = json.loads(args.input.read_text(encoding="utf-8"))
    rows = data["experiments"]
    text = [
        "# 真实Benchmark记录",
        "",
        "结果由scripts/summarize_benchmarks.py直接读取JSON生成。每个正式case运行一次；早期探索结果另外保留。",
        "",
        f"环境：{data['system']}；Python {data['python'].split()[0]}；{data['logical_cpus']}逻辑CPU；物理内存{data['ram_bytes']:,}字节。",
        f"源码与benchmark脚本SHA-256：`{data['source_tree_sha256']}`。每个子case记录同一源码指纹，运行中修改源码会失败。",
        "",
        "命令：",
        "",
        "```powershell",
        "python benchmarks/run.py --sizes 10000 100000 --processes 1 2 4 8 --embedding <已显式缓存的all-MiniLM-L6-v2目录> --results benchmarks/results/2026-12-25.json",
        "python benchmarks/run.py --sizes 1000000 --generate-only",
        "```",
        "",
        "本机硬件核查为Intel Core i7-11800H（8核16线程）。种子42；原始JSON记录依赖版本、文件字节数、SHA与参数。生成器支持100万；本轮实际处理只运行1万/10万。",
        "",
        "## 读取方式",
        "",
        "| 记录数 | 方式 | 秒 | 条/秒 | 峰值RSS MiB |",
        "|---|---|---:|---:|---:|",
    ]
    for r in rows:
        if r["experiment"] == "reading":
            text.append(
                f"| {r['records']} | {r['mode']} | {r['case_seconds']:.4f} | {r['throughput_records_per_second']:.0f} | {r['peak_rss_bytes_parent_and_children'] / 1048576:.2f} |"
            )
    text += [
        "",
        "full_array使用JSON数组，格式有差异；full_jsonl与stream_jsonl/chunk_jsonl使用相同JSONL，便于对照。所有读取方式的记录数与文本长度checksum相同。流式内存较稳定，但解析/生成器有开销，不能保证更快。chunk_jsonl是有界批次迭代，不等价于向量化处理。",
        "",
        "## 进程与端到端处理",
        "",
        "| 实验 | 记录数 | 进程 | 秒（含导出） | 条/秒 | 峰值父子RSS MiB | 保留 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        if r["experiment"] in {"parallel", "scaling"}:
            text.append(
                f"| {r['experiment']} | {r['records']} | {r['workers']} | {r['case_seconds']:.3f} | {r['throughput_records_per_second']:.0f} | {r['peak_rss_bytes_parent_and_children'] / 1048576:.2f} | {r['kept']} |"
            )
    text += [
        "",
        "进程增加提高部分CPU清洗吞吐，同时增加解释器、队列和序列化内存。4→8进程的边际收益需与RSS增长一起比较。scaling固定SQLite精确去重；稳定RSS不表示磁盘占用不增长，也不适用于MinHash/向量全量内存索引。pipeline报告处理时间不含导出；上表使用子case端到端时间，原始JSON另记解释器启动在内的wall时间。",
        "",
        "## 去重质量",
        "",
        "| 方式 | 样本数 | Precision | Recall | F1 | 误删率 | 漏删率 | 秒 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        if r["experiment"] == "dedup":
            m = r["metrics"]
            text.append(
                f"| {r['mode']} | {r['records']} | {m['precision']:.4f} | {m['recall']:.4f} | {m['f1']:.4f} | {m['false_deletion_rate']:.4f} | {m['missed_duplicate_rate']:.4f} | {r['case_seconds']:.3f} |"
            )
    text += [
        "",
        "标签由生成器明确指定：原文/大小写空白/尾部编辑为重复，其他独立样本为非重复。部分符号样本只差数字，LSH会产生高相似候选但标签视其为不同，这些误删如实计入FP。MinHash有漏召回；没有宣称发现全部近重复。语义仅120条且使用含随机字串的合成语料，不能拿分数评价真实语义能力，也不能与2000条方法的运行时间直接作公平速度比较。MiniLM确为公开预训练模型，revision见models.md。",
        "",
        "## 质量阈值",
        "",
        "| 阈值 | 样本数 | 保留数 | 误删率 | 漏删率 | F1 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        if r["experiment"] == "quality_threshold":
            m = r["metrics"]
            text.append(
                f"| {r['threshold']} | {r['records']} | {r['kept']} | {m['false_deletion_rate']:.4f} | {m['missed_duplicate_rate']:.4f} | {m['f1']:.4f} |"
            )
    text += [
        "",
        "质量标签仅将构造的极端符号例标为负例，不代表对所有自然文本有完美识别。过高阈值会删除全部正例；保留这一负结果，不能用更严格阈值自动等同更好质量。",
        "",
        "## 计量与探索记录",
        "",
        "RSS在独立子进程外部每20ms采样，并递归累加子进程；短case可能漏瞬时峰值，共享内存页可能重复计数。读缓存、温度、系统负载和单次实验噪声未完全控制。没有TB级、真实生产集群或GPU吞吐结论。",
        "",
        "首轮探索记录保存在benchmarks/results/exploratory-before-html-flush-fix.json。该轮发现HTMLParser没有close导致尾部不完整实体文本丢失，随后修复并新增回归测试。该探索文件在加入源码指纹仪器前产生，不能当成最终源码性能；正式结果以当前JSON的源码指纹为准。",
        "",
        "Precision=TP/(TP+FP)，Recall=TP/(TP+FN)，F1为二者调和平均；误删率=FP/(FP+TN)，漏删率=FN/(FN+TP)。每条记录标签与预测在benchmark过程计算，原始JSON保留四格表。",
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n".join(text) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
