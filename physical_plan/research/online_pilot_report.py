"""Join frozen online search evidence with same-round native GPU measurements."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import statistics


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("suite", type=Path)
    a = cli.parse_args()
    root = a.suite
    config = json.loads((root / "config.json").read_text())
    searches = json.loads((root / "search-results.json").read_text())
    measurements = json.loads((root / "gpu-results/measurements.json").read_text())
    if not (root / "gpu-results/FINISHED").exists():
        raise ValueError("GPU replay has not completed")
    grouped = defaultdict(list)
    for r in measurements:
        grouped[r["query"], r["name"]].append(r)

    def measured(q, name):
        rows = [r for r in grouped[q, name] if r["phase"].startswith("measure-")]
        valid = [
            r
            for r in rows
            if r["status"] == "ok"
            and r.get("full_answer_match")
            and r.get("actions_match")
            and r.get("effects_match")
            and r.get("exec_ms") is not None
        ]
        if len(valid) != 3:
            return dict(
                ok=False,
                statuses=[r["status"] for r in grouped[q, name]],
                raw_ms=[r.get("exec_ms") for r in rows],
                stderr_files=[
                    f"gpu-results/{q}-{name}-{r['phase']}.stderr"
                    for r in grouped[q, name]
                ],
            )
        values = [r["exec_ms"] / 1000 for r in valid]
        return dict(
            ok=True,
            median=statistics.median(values),
            minimum=min(values),
            maximum=max(values),
            raw_s=values,
        )

    from .online_pilot import signature

    history = set()
    prior = root.parent / "C5-new-orders-20261204"
    if (prior / "plans.json").exists():
        for plan in json.loads((prior / "plans.json").read_text()):
            history.add(signature(plan["program"]))
    history_meta = dict(
        source=str(prior / "plans.json"),
        sha256=hashlib.sha256((prior / "plans.json").read_bytes()).hexdigest()
        if history
        else None,
    )
    (root / "prior-measurement-check.json").write_text(
        json.dumps(history_meta, indent=2)
    )
    previous_by_query = defaultdict(set)
    for sig in history:
        previous_by_query["C5"].add(sig)
    earlier = root.parent / "P0-v3-generated-seed41-43-47" / "online-results.json"
    if earlier.exists() and earlier.parent != root:
        for record in json.loads(earlier.read_text()):
            if record["status"] == "gpu_verified":
                previous_by_query[record["query"]].add(record["plan_signature"])
    table = []
    for s in searches:
        q = s["query"]
        controls = []
        for qq, name in grouped:
            if qq == q and name.startswith("control-"):
                m = measured(q, name)
                if m["ok"]:
                    controls.append((m["median"], name))
        best = min(controls) if controls else None
        row = dict(
            query=q,
            split="development-validation"
            if s.get("checkpoint_selection")
            else "development-gradient-train",
            seed=s["seed"],
            budget="60 steps x 2 restarts",
            planning_s=s["planning_s"],
            plan_signature=s.get("signature"),
            hard_task_file=f"{q}/{s['seed']}/task.json",
            native_program_file=f"{q}/{s['seed']}/program.tsv",
            predicted_s=s.get("predicted_s"),
            execution_median_s=None,
            execution_range_s=None,
            execution_raw_s=None,
            correctness_trajectory=None,
            seen_gradient_training=s.get("seen_training"),
            seen_query_measured_pool=s.get("seen_query_pool"),
            seen_prior_online_gpu=s.get("signature") in previous_by_query[q],
            seen_same_query_previously=s.get("seen_query_pool")
            or (s.get("signature") in previous_by_query[q]),
            initial=s.get("initial"),
            measured_pool_best_s=best[0] if best else None,
            measured_pool_best_plan=best[1] if best else None,
            execution_ratio=None,
            total_search_plus_execution_s=None,
            total_ratio=None,
            status=s["status"],
        )
        if s["status"] == "generated":
            m = measured(q, "search-" + str(s["seed"]))
            row["correctness_trajectory"] = m["ok"]
            if m["ok"]:
                row.update(
                    execution_median_s=m["median"],
                    execution_range_s=[m["minimum"], m["maximum"]],
                    execution_raw_s=m["raw_s"],
                    execution_ratio=m["median"] / best[0] if best else None,
                    total_search_plus_execution_s=s["planning_s"] + m["median"],
                    total_ratio=(s["planning_s"] + m["median"]) / best[0]
                    if best
                    else None,
                    status="gpu_verified",
                )
            else:
                row.update(status="gpu_failed", failure=m)
        table.append(row)
    with (root / "online-results.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(table[0]))
        writer.writeheader()
        for r in table:
            writer.writerow(
                {
                    k: json.dumps(v) if isinstance(v, (dict, list)) else v
                    for k, v in r.items()
                }
            )
    (root / "online-results.json").write_text(json.dumps(table, indent=2))
    by_query = defaultdict(list)
    for r in table:
        if r["status"] == "gpu_verified":
            by_query[r["query"]].append(r)
    query_summary = [
        dict(
            query=q,
            verified_seeds=len(rs),
            mean_execution_ratio=statistics.mean(r["execution_ratio"] for r in rs),
            mean_total_ratio=statistics.mean(r["total_ratio"] for r in rs),
            mean_planning_s=statistics.mean(r["planning_s"] for r in rs),
            novel=sum(not r["seen_query_measured_pool"] for r in rs),
        )
        for q, rs in sorted(by_query.items())
    ]
    (root / "query-summary.json").write_text(json.dumps(query_summary, indent=2))
    controls = [
        dict(query=q, name=name, **measured(q, name))
        for q, name in grouped
        if name.startswith("control-")
    ]
    (root / "control-pool-measurements.json").write_text(json.dumps(controls, indent=2))
    valid = [r for r in table if r["status"] == "gpu_verified"]
    summaries = {}
    for fold in ("development-validation", "development-gradient-train"):
        rows = [r for r in valid if r["split"] == fold]
        summaries[fold] = dict(
            searches=len(rows),
            queries=len({r["query"] for r in rows}),
            mean_execution_ratio=statistics.mean(r["execution_ratio"] for r in rows)
            if rows
            else None,
            mean_total_ratio=statistics.mean(r["total_ratio"] for r in rows)
            if rows
            else None,
        )
    report = f"""# P0-v3 软矩阵在线生成与 GPU 验证

本实验锁定 P0-v3 和 P0-v3-seed41/development-split.pt，哈希见 config.json。138 条实测记录参与梯度训练，57 条参与检查点选择。验证查询为 C3、C5、R6、G2、G5，全部结果继续作为开发实验。

## 运行流程

本轮 {len(config["queries"])} 条查询，每查询种子 41、43、47。每个种子 2 次独立重启，各 60 步。冻结 theta，固定 X44、S、双层 V、作用域与约束。优化可选 M/U 的 logits，按估计时间、掩码和退火约束目标更新。每 10 步及最后一步解码，合法且符合平台 compile_program 能力的硬计划按冻结模型重新评分。规范 forward 计划作为显式保底初始化。

查询输入来自发布布局，label_stats 仍为空。规划前 GPU 快照见 config.json，是本轮开始前 nvidia-smi 的显存和利用率。它与训练 READY 后显存口径有差别，此差别保留。共享 GPU 负载不能保证独占。

搜索决策未读取候选真实耗时、答案数、中间基数或已测最佳身份。最终 theta 逐值相等。{len(searches)} 份 search.json 保存目标、约束残差、硬解码拒绝原因、预测和搜索时钟。失败解码摘要和后端拒绝任务另存 rejected.json。每个最终结果保存 M/U、完整布局、解码程序及原生 program.tsv。

## GPU 核验与公平比较

同一 A100、同一原生二进制 SHA256、同一图与 p0-contract-output-ready-v1 协议。先公共图/LGF/CUDA 准备，后执行计划专属工作，结束于 DISTINCT 输出写出和同步。每查询所有生成计划及原候选按固定随机种子打乱，一次 warmup、三次正式测量。某个准确任务首次失败则保留失败证据并停止该任务后续重复。

结果逐字节比较完整 dense 答案，检查原生 ACTION 与提交的指令相等，另外检查 WALK 方向入口、MAT、FIX 轮和 WCOJ 顺序的实际副作用日志。原始 stdout、stderr、rows 和 measurements.json 全部保留。搜索墙钟和 GPU 执行时钟单列。排名使用三次正式中位数，范围和最小值另存，未混用历史时钟。

“已测最佳”限于本轮成功完成的原发布候选池。生成计划可能优于此池。warmup 失败或不足三次的对照无法构成同轮最佳，其失败不隐藏。

## 新计划判定

签名标准化物理槽编号，消除冗余括号与同类串接/并集结合括号，保留方向、种子、物化、变量顺序、依赖、输出和各指令顺序。签名相同的槽位替换不视为新计划。与梯度训练计划和本查询已测候选分别检查。C5 还核对此前已完成的五种变量序 GPU 记录，seen_same_query_previously 综合当前池和此前记录，seen_query_measured_pool 单列当前 P0-v3 池，验证查询参与检查点选择的事实单独记录。

## 结果摘要

状态分布为 {dict(Counter(r['status'] for r in table))}。分组统计为 {summaries}。下面每行是一个种子的独立搜索结果，同一物理计划可被多个种子重新生成。

| 查询 | 划分 | 种子 | 搜索秒 | 初始计划 | 新于本查询候选池 | 实测中位秒 | 同轮已测最佳秒 | 执行差距比 | 搜索加执行差距比 | 状态 |
|---|---|---:|---:|---|---|---:|---:|---:|---:|---|
"""
    for r in table:
        fmt = lambda v: "—" if v is None else f"{v:.4f}"
        report += f"| {r['query']} | {r['split']} | {r['seed']} | {r['planning_s']:.3f} | {r['initial']} | {not r['seen_query_measured_pool'] if r['seen_query_measured_pool'] is not None else '—'} | {fmt(r['execution_median_s'])} | {fmt(r['measured_pool_best_s'])} | {fmt(r['execution_ratio'])} | {fmt(r['total_ratio'])} | {r['status']} |\n"
    report += """
## 结果解释与复跑

online-results.csv 为逐行主表，含全部用户要求字段、预测时间、原始三次数值及范围、训练见过与候选见过的标记。control-pool-measurements.json 保存对照池三次中位数与失败。query-summary.json 保存逐查询各种子均值。所有种子均进入报告，没有按实际最快种子挑选结果。

已有候选逐个评分结果仍保存在 training/P0-v3-seed41，表明估价器评分能力。该类结果不归为在线生成结果。当前学习数据只有成功记录，没有显存和物化头监督。软搜索可能得到估价较好但真实较慢的方案，按本表实际记录判断。

本轮计划比值来自共享 GPU 的小图三次测量。耗时范围重叠时不作稳定加速结论。搜索成本在本图可能远高于节省的执行时间，total_ratio 明确保留该开销。在线硬解码通过只能证明符合研究侧检查，真实可执行性以本轮 GPU 记录为准。

在线配置见 config.json，查询目录按 seed 保存任务。搜索复跑使用 physical_plan.research.online_pilot，相同 checkpoint、release、environment 和配置。GPU 复跑使用 run_generated_gpu.py 和 config 中的准确二进制，每次新建输出目录。
"""
    (root / "在线生成实验报告.md").write_text(report)
    (root / "artifacts.json").write_text(
        json.dumps(
            {
                str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in root.rglob("*")
                if p.is_file() and p.name != "artifacts.json"
            },
            indent=2,
        )
    )
    print(summaries)


if __name__ == "__main__":
    main()
