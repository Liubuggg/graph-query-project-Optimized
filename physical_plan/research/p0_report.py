"""Publish verifiable summaries of a completed P0 development training run."""
import argparse
import csv
import itertools
import json
import math
from pathlib import Path
import re
import statistics

from .data import write_json
from .p0_training import load_release
from .train import load_checkpoint
from .search import optimize
from .representation import canonical_plan, HardPlan, validate_plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--training", type=Path, required=True)
    args = parser.parse_args()
    root, out = args.release, args.training
    manifest, env, raw, records, collisions, excluded = load_release(root)
    for r, p, ex in records:
        log = (root / "runs" / r["run_id"] / "stderr.log").read_text()
        t = re.search(r"TIME .*exec_ms=([\d.]+)", log)
        ready = re.search(r"READY free_bytes=(\d+)", log)
        if (
            not t
            or not ready
            or float(t[1]) / 1000 != ex.time_s
            or int(ready[1]) / 2**30 != ex.environment["free_gib"]
        ):
            raise ValueError("native time or READY resources disagree with index")
    table = list(csv.DictReader((out / "predictions.csv").open()))
    for row in table:
        for key in ("measured_s", "predicted_s", "min_s", "max_s"):
            row[key] = float(row[key])
    defaults = {}
    for p in json.loads((root / "plans.json").read_text()):
        if not p["matrix_gap"]:
            defaults.setdefault(p["query"], p["name"])
    selection, correct, total = [], 0, 0
    for q in sorted(defaults):
        candidates = [r for r in table if r["query"] == q]
        best = min(r["measured_s"] for r in candidates)
        chosen = min(candidates, key=lambda r: r["predicted_s"])
        default = next(r for r in candidates if r["plan"] == defaults[q])
        for x, y in itertools.combinations(candidates, 2):
            if x["max_s"] < y["min_s"] or y["max_s"] < x["min_s"]:
                total += 1
                correct += int(
                    (x["measured_s"] - y["measured_s"])
                    * (x["predicted_s"] - y["predicted_s"])
                    > 0
                )
        selection.append(
            dict(
                query=q,
                selected=chosen["plan"],
                ratio=chosen["measured_s"] / best,
                default=default["plan"],
                default_ratio=default["measured_s"] / best,
            )
        )
    write_json(out / "selection-reviewed.json", selection)
    write_json(
        out / "noise-aware-ranking.json",
        dict(
            criterion="disjoint observed three-run ranges", correct=correct, total=total
        ),
    )
    split = json.loads((out / "split_training.json").read_text())
    metrics = split["epochs"][split["best_epoch"] - 1]["validation"]
    audit = json.loads((out / "data_audit.json").read_text())
    fit = json.loads((out / "fit_metrics.json").read_text())
    model = load_checkpoint(out / "development-fit.pt")
    c5 = [(p, e) for r, p, e in records if p["query"] == "C5"]
    left = next(e for p, e in c5 if p["name"] == "wcoj-x-y-z")
    right = next(e for p, e in c5 if p["name"] == "wcoj-y-x-z")
    import torch

    torch.set_num_threads(1)
    with torch.no_grad():
        pred = [
            model(e.layout, e.M, e.U, left.environment, e.deadline_s)["log_time"].item()
            for e in (left, right)
        ]
    write_json(
        out / "matrix_example.json",
        dict(
            query="C5",
            same_X=left.layout.X == right.layout.X,
            same_Vs=left.layout.Vs == right.layout.Vs,
            same_Vt=left.layout.Vt == right.layout.Vt,
            same_M=left.M == right.M,
            changed_U=[
                dict(row=i, before=a, after=b)
                for i, (a, b) in enumerate(zip(left.U, right.U))
                if a != b
            ],
            common_environment=left.environment,
            predicted_log_times=pred,
        ),
    )
    state = {k: v.clone() for k, v in model.state_dict().items()}
    search = optimize(
        model,
        left.layout,
        left.environment,
        steps=60,
        restarts=2,
        seed=41,
        time_limit_s=45,
    )
    if any(not torch.equal(v, state[k]) for k, v in model.state_dict().items()):
        raise ValueError("theta changed")
    hard = HardPlan.from_dict(search["plan"])
    validate_plan(left.layout, hard)
    baseline = canonical_plan(left.layout)
    search["changed_M_cells"] = sum(
        a != b for x, y in zip(hard.M, baseline.M) for a, b in zip(x, y)
    )
    search["changed_U_cells"] = sum(
        a != b for x, y in zip(hard.U, baseline.U) for a, b in zip(x, y)
    )
    write_json(out / "search_reviewed.json", search)
    report = f"""# P0-v2 真实测量监督训练报告

固定使用 P0-v2，全批次属于 development_pilot。图为 SO6M 的 3,000 行边样本，包含 2,958 条不同标签有向边、3,344 个实际顶点。本轮在 CPU 训练，沿用 X44、M、双层 V 和统一 U，模型结构保持现有实现。

## 数据与时钟

逐文件核对 release.json 中的 SHA256，重建矩阵布局并运行发布包的计划编译核验。对 108 条样本另从原生 stderr 核对 TIME 与 READY，完整答案及动作也逐条核对。185 条记录中，37 条 acceptance、37 条 warmup 不用于训练，R4 种子扩展的三条 measure 因入口决策未编码而排除。

时间标签为 READY 后原生 exec_ms / 1000，包含计划工作、CPU 关联调度、物化、WCOJ、传输与最终输出。未再次扣除初始准备。Worked example 和 release 哈希见 data_audit.json。查询名、计划名、结果数、时间及中间量不进入网络。

| 监督头 | 有效原始测量 | 取每计划中位数后的训练记录 |
|---|---:|---:|
| 时间 | 108 | 36 |
| 完成 | 108 | 36 |
| 峰值工作显存 | 0 | 0 |
| 累计物化字节 | 0 | 0 |

全部成功，完成标签全部为 1，只能验证该头反向传播。预算与利用率缺测，环境输入只有 READY 可用显存，其余字段使用缺失位。中位数样本的时间和环境分别取同计划三次测量的中位数，未将重复测量拆到两侧。

## 训练及结果

AdamW、lr=0.001、weight decay=0.0001、梯度裁剪 1、seed=41、CPU 单线程。每查询等权组织 batch。监督权重为时间 1、完成 0.5，显存因无有效标签自动屏蔽，辅助物化和排序均为 0。120 轮全开发集拟合保存 development-fit.pt。每轮损失见 fit_history.json。

全开发集回代平均绝对 log1p 时间误差为 {fit['absolute_log_error']['log_time']:.6f}，常数预测为 {fit['constant_log_error']:.6f}。12 个查询的平均选中计划耗时 / 本池实测最短中位数为 {fit['verified_selection_ratio']:.6f}。所有严格中位数计划对排序准确率为 {fit['pairwise_accuracy']:.4f}，有 {correct}/{total} 对在三次测量范围完全分离时被正确排序。范围重叠可在 predictions.csv 中复查。回代结果用于接线和拟合验收。

另做开发内部模板隔离演练。C3、C5、R6 的 9 个计划放验证侧，其他 27 个计划训练，族和 alpha 模板均不重叠。60 轮中第 {split['best_epoch']} 轮被选为检查点 development-split.pt。验证 log 时间误差为 {metrics['absolute_log_error']['log_time']:.6f}，三个验证查询的选优比为 {metrics['verified_selection_ratio']:.6f}。该验证参与检查点选择，后续独立模板仍需留出正式测试集。

## 逐查询选优

| 查询 | 回代模型所选 | 相对本池最佳 | 默认计划 | 默认相对最佳 |
|---|---|---:|---|---:|
"""
    for row in selection:
        report += f"| {row['query']} | {row['selected']} | {row['ratio']:.4f} | {row['default']} | {row['default_ratio']:.4f} |\n"
    report += f"""
默认取发布 plans.json 中该查询第一份已编码计划，完整逐计划预测见 predictions.csv，模板隔离预测见 split_predictions.csv。

## 表示与搜索验收

检查点重载逐值一致。C5 改变 WCOJ 前两步顺序时 X、M、V 保持一致，U 的两行互换，固定环境下模型能产生不同评分，详见 matrix_example.json。软计划可变 cover、deps、mat、order 均有非零有限梯度，固定 S 保持一致，见 gradient_check.json。60 步、2 次重启后返回 {search['origin']}，相对规范计划改变 M 中 {search['changed_M_cells']} 格、U 中 {search['changed_U_cells']} 格。硬解码通过，theta 完全相同。搜索仅使用估价器评分，没有读取真实耗时。硬解可执行性仍需由发布平台编译和运行验证。

## 下一批最需要补的观测

发布 task 的 label_stats 为空，当前 X 中标签规模属性未知。本轮忠实使用这些输入。P1 应封存真实逐标签统计，并让离线与在线统一通过同一编码器构建。

R2/R5 分支候选采用等价改写后的语法布局，同一原查询的固定 X/S/V 因而会变化。目前能评估这些已发布硬计划的代价，但原固定布局的软搜索不能自动生成该改写候选。需明确统一改写表示后再评估跨改写搜索。

GPU 环境变化极小，完成头无负例，显存/物化头无标签。下一批应补不同图规模、未见模板、可信峰值工作显存及完整物化计数，并区分 GPU OOM、主机容量和进程超时。小图多数计划的三次测量范围重叠，扩大规模和重复测量后再评价稳定的排序优势。

## 复跑

在仓库根目录，用装有 PyTorch 的 Python 运行。输出路径必须新建。

```bash
/opt/anaconda3/bin/python -m physical_plan.research.p0_training --release experiments/so6m-workload-pilot/releases/P0-v2 --out experiments/so6m-workload-pilot/training/P0-v2-reproduce
/opt/anaconda3/bin/python -m physical_plan.research.p0_report --release experiments/so6m-workload-pilot/releases/P0-v2 --training experiments/so6m-workload-pilot/training/P0-v2-reproduce
```

软件版本、源文件哈希和配置见 software.json。release 原文件保持封存。此前目录 P0-v2-seed41 与 P0-v2-seed41-run2 分别保存适配失败记录和中间运行，本次交付以 P0-v2-final-seed41 为准。
"""
    (out / "训练验收报告.md").write_text(report)
    print("report", out / "训练验收报告.md")


if __name__ == "__main__":
    main()
