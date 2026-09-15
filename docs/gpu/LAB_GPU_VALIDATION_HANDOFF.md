# 实验室 GPU 验证交接单

更新日期：2026-09-15

## 当前代码状态

- 正式主线是标准 all-pairs RPQ。
- 六个 GraphX CPU 引擎为 `naive`、`labelindex`、`delta`、`frontier`、`hybrid`、`optimized`。
- DataFrame CPU/GPU 共用 `GpuRPQEngine`；GPU 版是基础 RAPIDS 迁移，不含 Parquet、自定义 CUDA 或机器学习优化。
- `async`、GraphFrames、旧状态模型和本科实验结果均已移到 `archive/`，不参与编译。
- GraphFrames 依赖已从 `build.sbt` 删除。

## 本机已通过的检查

1. `Test / compile`：通过。
2. `semantics.RPQSemanticChecks`：全部通过。
3. 六个 GraphX 引擎在 `test.txt`、查询 `c+` 上均正常收敛，并得到相同结果。
4. DataFrame CPU 在同一小图上得到相同结果。
5. `sbt assembly`：通过。
6. 所有本地与 Slurm 脚本均通过 `bash -n`。

共同的小图结果：

```text
Vertices: 5
Edges: 5
Result pairs: 10
Iterations: 3
New product states / Messages: 20
Converged: true
Max shortest result depth: 3
Avg shortest result depth: 1.6
Total product states: 25
```

## 集群上需要验证的内容

在拉取本次整理后的代码后执行：

```bash
sbt "Test / compile"
sbt "Test / runMain semantics.RPQSemanticChecks"
sbt assembly
bash -n scripts/slurm/run_dataframe_cpu.sbatch
bash -n scripts/slurm/run_gpu_basic.sbatch
```

然后分别提交：

```bash
sbatch scripts/slurm/run_dataframe_cpu.sbatch
RAPIDS_PLUGIN_JAR=/实际路径/rapids-4-spark.jar \
  sbatch scripts/slurm/run_gpu_basic.sbatch
```

需要核对：

- CPU 与 GPU 的 `Result pairs`、最短深度和 `Converged` 完全一致；
- RAPIDS explain 日志中确实存在 GPU 算子；
- `nvidia-smi` 监控 CSV 中有真实 GPU 利用率和显存占用；
- 退出码为 0，无 OOM 或 Spark executor 异常；
- 若 `Converged: false`，当前结果是不完整结果，不能用于正确性或性能结论。

不要从 `archive/` 恢复旧入口，也不要把旧本科日志与当前 all-pairs 指标直接比较。
