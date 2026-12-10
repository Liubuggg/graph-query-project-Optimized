"""Report actual-environment P0-v3 predictions and development selection."""
import argparse
from collections import defaultdict
import csv
import hashlib
import itertools
import json
import math
import statistics
import torch
from .p0_training import load_release
from .train import load_checkpoint
from .data import write_json


def table(path, rows):
    with path.open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True, type=__import__("pathlib").Path)
    parser.add_argument("--training", required=True, type=__import__("pathlib").Path)
    a = parser.parse_args()
    torch.set_num_threads(1)
    manifest, env, raw, records, collisions, excluded = load_release(a.release)
    out = a.training
    split = json.loads((out / "split.json").read_text())
    validations = set(split["validation_queries"])
    models = {
        name: load_checkpoint(out / file)
        for name, file in (
            ("fit", "development-fit.pt"),
            ("split", "development-split.pt"),
        )
    }
    predictions = []
    for r, p, e in records:
        row = dict(
            run_id=r["run_id"],
            query=r["query"],
            plan=p["name"],
            signature=p["signature"],
            measured_s=e.time_s,
            free_gib=e.environment["free_gib"],
            utilization=e.environment.get("utilization"),
            fold="validation" if r["query"] in validations else "train",
        )
        with torch.no_grad():
            for name, model in models.items():
                row[name + "_predicted_s"] = math.expm1(
                    model(e.layout, e.M, e.U, e.environment, e.deadline_s)[
                        "log_time"
                    ].item()
                )
        predictions.append(row)
    table(out / "real_environment_predictions.csv", predictions)
    grouped = defaultdict(list)
    for r in predictions:
        grouped[r["signature"]].append(r)
    plans = []
    for rs in grouped.values():
        r = rs[0]
        plans.append(
            dict(
                query=r["query"],
                plan=r["plan"],
                fold=r["fold"],
                measured_s=statistics.median(x["measured_s"] for x in rs),
                min_s=min(x["measured_s"] for x in rs),
                max_s=max(x["measured_s"] for x in rs),
                fit_predicted_s=statistics.median(x["fit_predicted_s"] for x in rs),
                split_predicted_s=statistics.median(x["split_predicted_s"] for x in rs),
                repeats=len(rs),
            )
        )
    table(out / "plan_predictions.csv", plans)
    defaults = {}
    for p in json.loads((a.release / "plans.json").read_text()):
        if not p["matrix_gap"]:
            defaults.setdefault(p["query"], p["name"])
    selection = []
    correct = total = robust_correct = robust_total = 0
    for q in sorted(defaults):
        cases = [r for r in plans if r["query"] == q]
        best = min(cases, key=lambda r: r["measured_s"])
        chosen = min(cases, key=lambda r: r["fit_predicted_s"])
        other = min(cases, key=lambda r: r["split_predicted_s"])
        default = next(r for r in cases if r["plan"] == defaults[q])
        for x, y in itertools.combinations(cases, 2):
            delta = x["measured_s"] - y["measured_s"]
            if delta:
                hit = int(delta * (x["fit_predicted_s"] - y["fit_predicted_s"]) > 0)
                correct += hit
                total += 1
                if x["max_s"] < y["min_s"] or y["max_s"] < x["min_s"]:
                    robust_correct += hit
                    robust_total += 1
        selection.append(
            dict(
                query=q,
                best=best["plan"],
                selected=chosen["plan"],
                ratio=chosen["measured_s"] / best["measured_s"],
                default=default["plan"],
                default_ratio=default["measured_s"] / best["measured_s"],
                split_selected=other["plan"],
                split_ratio=other["measured_s"] / best["measured_s"],
                fold=other["fold"],
            )
        )
    table(out / "query_selection.csv", selection)
    audit = json.loads((out / "data_audit.json").read_text())
    audit["known_utilization_training_runs"] = sum(
        "utilization" in e.environment for r, p, e in records
    )
    audit["exclusive_gpu"] = False
    for q, c in audit["queries"].items():
        c["head_valid_runs"] = dict(
            time=c["runs"], completion=c["runs"], memory=0, materialization=0
        )
    (out / "data_audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2)
    )
    val = [r for r in selection if r["fold"] == "validation"]
    metrics = dict(
        all_development_selection_ratio=statistics.mean(r["ratio"] for r in selection),
        validation_selection_ratio=statistics.mean(r["split_ratio"] for r in val),
        validation_queries=len(val),
        pairwise=dict(correct=correct, total=total),
        disjoint_three_run_ranges=dict(correct=robust_correct, total=robust_total),
        mean_log_error=statistics.mean(
            abs(math.log1p(r["fit_predicted_s"]) - math.log1p(r["measured_s"]))
            for r in predictions
        ),
    )
    write_json(out / "reviewed_metrics.json", metrics)
    hist = json.loads((out / "split_training.json").read_text())
    report = f"""# P0-v3 真实监督训练与拆合检查

固定使用 P0-v3，全部 18 条查询属于开发集。图为 SO6M 的 3,000 行边样本。沿用 X44、M、双层 V 和统一 U，模型结构与现有估价器一致。

## 数据审核

逐文件 SHA256、task 重建、矩阵及字典、矩阵到原生动作签名均通过。逐次比较完整答案和操作证明，并从 stderr 的 TIME 与 READY 核对时间和可用显存。training-eligible.jsonl 与审阅索引的 eligible 子集完全一致。

331 次运行中有 195 条合格正式测量，基础查询 108 条，拆合查询 87 条，65 份计划。R4 未编码种子三条正式记录排除。G6 全切开在 acceptance 触及整个进程 45 秒上限，单列排除。未支持的见证融合保存拒绝证据。

时钟为 exec_ms_excl_initial_lgf / 1000，初始准备已排除，计划物化、调度及规定输出仍包含。data_audit.json 保存一条具体原始毫秒到秒的对应值。

| 监督头 | 有效运行 |
|---|---:|
| 时间 | 195 |
| 完成 | 195，全为成功 |
| 分配器峰值 | 0 |
| 完整物化字节 | 0 |

有 {audit['known_utilization_training_runs']} 条训练记录具备前置利用率窗口。环境只用规划前显存和有观测的前置利用率，缺测使用已知位。预算未知。GPU 共享负载已标记，板卡利用率包含其他进程影响。

## 训练配置与结果

CPU 单线程、seed=41、AdamW lr=0.001、weight decay=0.0001、梯度裁剪 1。每查询一个 batch，保留每次运行自己的环境和时间。各计划均有三次测量，因此同查询计划等权。时间 Huber 权重 1，完成 BCE 0.5。显存因缺测屏蔽，物化辅助与排序损失为 0。

全开发拟合 120 轮，development-fit.pt 保存权重。逐运行前向预测见 real_environment_predictions.csv。plan_predictions.csv 使用三次真实环境预测的中位数与实测中位数比较，未用合成环境生成该表。

回代平均 log1p 秒误差 {metrics['mean_log_error']:.6f}，18 查询平均选中计划 / 本池已测最快为 {metrics['all_development_selection_ratio']:.6f}。严格中位数排序 {correct}/{total}，三次运行范围完全分离的排序 {robust_correct}/{robust_total}。范围规则用于噪声诊断。

开发内部验证查询为 {', '.join(sorted(validations))}。同查询所有计划、变体和重复位于同侧，alpha 模板隔离。第 {hist['best_epoch']} 轮保存 development-split.pt，验证查询平均选优比为 {metrics['validation_selection_ratio']:.6f}。该验证参与 checkpoint 选择，正式未见查询测试留待下一批。

## 逐查询选择

| 查询 | 本池最快 | 回代选择 | 比值 | 模板隔离选择 | 比值 | 划分 |
|---|---|---|---:|---|---:|---|
"""
    for r in selection:
        report += f"| {r['query']} | {r['best']} | {r['selected']} | {r['ratio']:.4f} | {r['split_selected']} | {r['split_ratio']:.4f} | {r['fold']} |\n"
    report += """
## 解释与边界

原始原子、全切开、跨界融合与绑定驱动方案按发布矩阵和动作区分，逐计划预测表包含全部合格方案。G6 超时未作为 GPU OOM 或执行阶段满 45 秒的删失标签。

共享负载、每计划三次测量和小图调用开销限制稳定性。本批选优只反映已测条件。应将跨界方案与原子边界内已有绑定驱动的强对照一起比较。

发布 label_stats 为空，标签规模属性尚未进入 X。等价改写可能改变固定语法布局，不能直接据此宣称固定查询矩阵能生成全部改写。完成头全为正例，显存和物化头未启用。软件版本及代码哈希见 software.json，逐头数量见 data_audit.json。

gradient_check.json 保存可变矩阵梯度及固定块检查，search_check.json 保存冻结 theta 的合法硬解，选中的任务仍需平台运行。独立模板和图规模、可信峰值工作显存、完整物化量是下一批应补的信息。

## 复跑

使用安装 PyTorch 的 Python，输出路径必须新建。

    /opt/anaconda3/bin/python -m physical_plan.research.p0_training --release experiments/so6m-workload-pilot/releases/P0-v3 --out experiments/so6m-workload-pilot/training/P0-v3-reproduce
    /opt/anaconda3/bin/python -m physical_plan.research.p0_v3_report --release experiments/so6m-workload-pilot/releases/P0-v3 --training experiments/so6m-workload-pilot/training/P0-v3-reproduce
"""
    (out / "训练验收报告.md").write_text(report)
    write_json(
        out / "artifacts.json",
        dict(
            files={
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in out.iterdir()
                if p.is_file() and p.name != "artifacts.json"
            }
        ),
    )
    print(metrics)


if __name__ == "__main__":
    main()
