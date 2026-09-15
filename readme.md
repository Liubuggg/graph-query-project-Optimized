# GraphPathQuery

GraphPathQuery 是一个 Scala 2.12 + Spark 3.5.1 的标准 all-pairs Regular
Path Query（RPQ）实验项目。系统把正则表达式构造成 NFA，并在数据图与 NFA
的乘积状态空间中求满足查询的不同 `(source, target)` 顶点对。

当前正式主线包括六个 GraphX CPU 引擎，以及一套由 DataFrame CPU/GPU 共用
的 NVIDIA RAPIDS 基础实现。历史 async、GraphFrames、旧状态模型和本科实验
结果已经移到 `archive/`，不再参与编译。

## 当前语义

图是有向、显式带标签的三列边表：

```text
srcVertexId dstVertexId label
```

当前查询标签为单字符，支持：

```text
a       单标签
ab      连接
a|b     并集
a*      零次或多次
a+      一次或多次
a?      可选
(...)   分组
```

每个图顶点都作为一个路径起点。执行状态为：

```text
(source, currentVertex, nfaState, shortestDepth)
```

同一个 `(source, currentVertex, nfaState)` 只访问一次。到达 NFA 接受状态后，
系统按 `(source, target)` 去重，并保留最短见证路径长度。`a*` 包含已有顶点
的空路径 `(v, v)`。

只有输出 `Converged: true` 时结果才是完整 all-pairs RPQ。达到
`maxIterations` 后仍有新状态时，程序会输出警告，结果可能不完整。

## 目录

```text
graph-query-project/
├── src/
│   ├── main/scala/
│   │   ├── main/           GraphX 与 DataFrame/GPU 正式入口
│   │   ├── query/          正则 AST、解析器和数据集查询映射
│   │   ├── automaton/      NFA、Thompson 构造和调试打印
│   │   ├── model/          标准 all-pairs GraphX 状态
│   │   ├── engine/         六个同步 GraphX 引擎
│   │   ├── gpu/            DataFrame CPU/GPU 共用实现
│   │   ├── optimization/   当前使用的转移矩阵与 ε-闭包缓存
│   │   ├── utils/          GraphX 图加载与统一结果统计
│   │   └── config/         当前运行安全上限
│   └── test/scala/semantics/
├── scripts/
│   ├── local/              本地语义检查和 GraphX 运行脚本
│   └── slurm/              实验室 CPU/GPU 提交脚本
├── docs/
│   ├── gpu/                GPU 指南与迁移问题
│   ├── literature/         论文与研究方向调研
│   └── presentations/      组会材料和图片
├── archive/                不参与编译的历史代码与本科实验
├── build.sbt
└── readme.md
```

归档内容的范围和使用限制见 [archive/README.md](archive/README.md)。研究文档
索引见 [docs/README.md](docs/README.md)。

## 正式入口

### GraphX CPU

入口：`main.Main`

| 引擎 | 当前执行差异 |
|---|---|
| `naive` | 直接查询 NFA 转移的正确性基线 |
| `labelindex` | 使用标签转移矩阵，每轮检查全部历史状态 |
| `delta` | 分布式 RDD join，传播上一轮新增状态 |
| `frontier` | 先过滤无新增状态的顶点，再执行分布式 join |
| `hybrid` | 转移矩阵、frontier 和本地 ε-闭包缓存 |
| `optimized` | 在 hybrid 基础上显式广播 ε-闭包缓存 |

六个引擎使用相同的 all-pairs 状态、去重、接受和统计口径。名称表示执行策略，
不表示不同 RPQ 语义。

### DataFrame CPU/GPU

入口：`main.GpuMain`

- `backend=cpu`：用 CPU 执行与 GPU 完全相同的 DataFrame 逻辑。
- `backend=gpu`：要求 `spark-submit` 加载 NVIDIA RAPIDS SQL 插件。

当前 GPU 版是基础迁移版本，不包含 Parquet、自定义 CUDA kernel、机器学习
调度或 cuRPQ 的专用数据结构。GraphX/RDD 引擎本身不会被 RAPIDS 加速。

## 构建与本地验证

编译：

```bash
sbt "Test / compile"
```

运行语义回归：

```bash
scripts/local/run_semantic_checks.sh
```

构建 assembly JAR：

```bash
sbt assembly
```

运行一个 GraphX 引擎：

```bash
scripts/local/run_graphx.sh /path/to/data.txt optimized 'a+'
```

依次运行六个 GraphX 引擎：

```bash
scripts/local/run_all_graphx_engines.sh /path/to/data.txt 'a+'
```

本地脚本默认使用 `~/spark-3.5.1-bin-hadoop3/bin/spark-submit` 和
`local[4]`。可通过 `SPARK_SUBMIT`、`SPARK_MASTER`、`ASSEMBLY_JAR` 覆盖。

## 实验室 CPU/GPU

环境检查：

```bash
scripts/slurm/check_gpu_environment.sh
```

DataFrame CPU 对照：

```bash
sbatch scripts/slurm/run_dataframe_cpu.sbatch
```

RAPIDS GPU 基础版：

```bash
sbatch scripts/slurm/run_gpu_basic.sbatch
```

GPU 运行前必须设置与集群 Spark、Scala、CUDA 版本匹配的
`RAPIDS_PLUGIN_JAR`。详细步骤见
[CRATER_GPU_BEGINNER_GUIDE.md](docs/gpu/CRATER_GPU_BEGINNER_GUIDE.md)。

## 结果字段

- `Result pairs`：不同 `(source, target)` 答案对数量。
- `Match source vertices`：至少产生一个答案的起点数。
- `Match vertices`：至少被一个起点匹配的目标点数。
- `New product states` / `Messages`：本轮新增乘积状态条目，不是网络包数。
- `Total product states`：访问过的 `(source, vertex, state)` 数量。
- `Max/Avg shortest result depth`：答案对最短见证路径的深度。
- `Converged`：是否在上限内自然收敛。

`Memory Usage` 目前只表示 Driver JVM 堆；GPU 显存由 Slurm 监控脚本另行记录。
`Throughput(edges/s)` 是输入边数除以端到端时间，不等于算法实际扫描边次数。

## 已知边界

- `main.Main` 当前使用 `config.Config.maxIterations`，默认值为 20。
- 输入边表无法表达不出现在任何边中的孤立顶点。
- 查询解析器当前按单字符解释标签。
- 标准 all-pairs 状态最坏可达到 `|V|² × |Q|`。
- 六个 GraphX 策略已完成语义对齐，但尚未完成统一大图性能评估。
- 旧日志、GraphFrames 和 async 结果只保存在归档中，不能作为当前实验结论。

更完整的问题清单见
[GPU_MIGRATION_KNOWN_ISSUES.md](docs/gpu/GPU_MIGRATION_KNOWN_ISSUES.md)。
