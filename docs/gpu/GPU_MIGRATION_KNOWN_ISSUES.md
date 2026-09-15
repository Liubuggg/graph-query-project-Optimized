# GPU 迁移前需要后续评估的问题

本文档记录本科毕业设计论文、旧 GraphX 代码与当前 DataFrame CPU/GPU 主线之间已经发现的不一致。2026-09-14 起，DataFrame 主线和六个同步 GraphX 引擎 `naive`、`labelindex`、`delta`、`frontier`、`hybrid`、`optimized` 已经改为标准 all-pairs RPQ。已作废的 `async`、独立的 GraphFrames 实验入口以及旧状态模型已移入 `archive/`，不再参与编译。

## P0 直接影响算法语义与结果正确性

### 1 旧 GraphX 深度字段的含义与更新方向不一致

`VertexState.states` 的注释是 `state -> minDepth`，但 `NaiveStateEngine` 等传播代码只在新深度大于旧深度时更新，实际保存的是当前发现的较大深度。论文也描述了“保留更大深度”的规则。

后续需要明确研究目标究竟是最短到达深度、最长受限深度，还是只记录顶点与自动机状态是否访问过。该选择会影响环上重复传播、收敛条件、消息数量和最大深度统计。

当前处理：DataFrame CPU/GPU 主线和六个同步 GraphX 引擎都按 `(source, vertex, NFA state)` 去重，并把 `depth` 定义为首次发现该乘积状态时的最短见证路径长度。代码中不再存在隐含的固定深度 20 限制，只保留显式 `maxIterations` 安全上限。

### 2 查询编号过去没有按数据集区分（DataFrame 主线已修正）

旧 `QueryMapper.scala` 只有 LiveJournal 的 Q1 至 Q8 生效，使用相同 Q1 编号运行不同数据集时会错误套用 LiveJournal 正则表达式。

当前处理：查询映射已经改为 `(datasetPath, queryId) -> regularExpression`，按文件名识别 LUBM、LiveJournal 和 Patents。无法识别数据集时，Q 编号会报错；仍可直接传入原始正则表达式。

后续可选工作：如果数据集名称继续增加，再把查询目录从源码移到版本化配置文件。

## P1 直接影响 CPU 与 GPU 性能结论

### 3 当前执行时间没有完整覆盖 Spark 延迟计算

Spark 的 DataFrame 和 RDD 转换是延迟执行的。部分代码在最终 `count` 等 action 之前记录结束时间，因此可能漏掉结果物化时间；同一个中间结果被多次 action 触发时，也可能产生重复计算。

后续应统一定义并分别记录：数据加载时间、预处理时间、核心迭代时间、结果物化时间和端到端时间。CPU 与 GPU 必须使用相同计时边界。

迁移阶段处理：新入口同时输出 `Execution Time` 和 `Core Iteration Time`，并在关键 DataFrame 上先物化再计时或释放。

### 4 当前内存指标只代表 Driver JVM 堆

`Runtime.getRuntime` 只能看到当前 JVM 的堆使用量，看不到其他 Spark executor、堆外内存、缓存、shuffle、GPU 显存以及 GPU 内存池，因此不能用于完整的 CPU/GPU 内存对比。

后续应分别记录 JVM 堆、Spark executor/存储内存、进程 RSS、GPU 峰值显存和显存时间序列。

迁移阶段处理：保留原来的 `Memory Usage(MB)` 字段，同时由 Slurm 脚本通过 `nvidia-smi` 生成独立 GPU 监控 CSV，避免把两者混为一个指标。

### 5 原版与迁移版的 Messages 统计口径不同

原 GraphX 版在 `sendMsg` 中按“产生非空消息的边”调用本地计数器；这个计数器在 Spark 重算、多个 executor 和本地模式下都可能得到不同结果。新 DataFrame 版按本轮新增的 `(source, vertex, state)` 乘积图状态行计数。因此，二者的 `Messages` 数值不能直接做一一相等的正确性断言。

后续应先确定论文所说的消息究竟是边消息、目标顶点消息、状态条目，还是传输字节数，再为 CPU/GPU 建立同一统计定义。

当前处理：CPU/GPU DataFrame 版采用完全相同的“新增乘积图状态”口径；六个同步 GraphX 引擎也统一输出 `New product states`。正确性对齐以 `Result pairs` 集合及其最短深度为准，而不是以旧消息数为准。

### 6 GraphX 版本不能通过 Spark GPU 插件直接加速

GraphX 和 RDD 算子不在 NVIDIA Spark SQL GPU 插件的加速范围内。即使申请了 GPU，原 `main.Main` 仍然会在 CPU 上运行。

迁移阶段处理：当前六个 GraphX 引擎作为标准 all-pairs CPU 基线；另有等价的 DataFrame 执行后端，使用同一份 DataFrame 代码做 CPU/GPU 对照。必须通过 Spark 的 GPU explain 日志和 `nvidia-smi` 利用率证明核心算子确实进入 GPU。

### 6.1 同步 GraphX 引擎已经语义对齐，但尚未完成大图性能优化

本次迁移优先保证六个同步 GraphX 引擎执行同一套标准 all-pairs 语义。`delta` 和 `frontier` 已经取消把全部边 `collect` 到 Driver 的旧做法，改为分布式 RDD join；小图运行中仍可见 GraphX 关于不同 VertexPartition 索引 join/diff 较慢的警告。

当前判断：这是性能和分区复用问题，不是答案错误。不能根据小图耗时给六种策略排序，也不能把迁移本身写成已经获得加速；需要在实验室集群上用同一数据、分区数、缓存边界和预热方式单独评测。

## P2 影响维护性与论文表述一致性

### 7 README 中的状态字段说明曾经过时（已修正）

旧 README 把 GraphX 状态描述成 `states` 和 `sources`，但旧 `VertexState` 实际字段是 `states` 和 `frontier`。

当前处理：README 已经明确 DataFrame 状态和六个同步 GraphX 引擎的 `AllPairsVertexState` 定义，不再声称旧 `VertexState` 保存 source。

后续工作：论文正文中的旧数据结构和指标定义也需要同步修订。

### 8 旧结果只统计匹配顶点而非完整源点目标点对（DataFrame 主线已修正）

旧实现给所有顶点放入初始自动机状态，但没有保留 source id，只能统计匹配目标顶点，不能区分多个起点到达同一终点。

当前处理：DataFrame CPU/GPU 主线和六个同步 GraphX 引擎的状态均已增加 `source`，最终输出去重后的 `(source, target)`，`a*` 包含每个已有顶点的空路径自反对。七种实现已在人工小图上逐项核对答案集合和最短深度。

影响：状态空间最坏可达到 `|V|² × |Q|`，比旧“匹配目标顶点”口径显著增大；旧实验统计必须重新生成。

## 建议修复顺序

1. 在实验室 GPU 上运行已加入的小图语义回归检查，并核对 CPU/GPU `Result pairs` 集合。
2. 决定如何处理 `maxIterations`：取消正确性截断，或正式定义 bounded RPQ。
3. 在真实数据上比较六个同步 GraphX 策略，确认分布式 join 和 GraphX triplet 两类实现的性能、内存和分区行为。
4. 统一计时与消息统计边界。
5. 完善 CPU、Spark 和 GPU 内存统计。
6. 同步修订论文正文并重新生成 all-pairs 实验数据。
7. 语义基线稳定后，再开展 Parquet、调度或机器学习优化。
