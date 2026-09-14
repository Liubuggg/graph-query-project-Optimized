# GPU 迁移前需要后续评估的问题

本文档只记录本科毕业设计论文、代码与实验统计之间已经发现的不一致。GPU 迁移阶段暂不改变这些历史行为，先保证原 GraphX 版、DataFrame CPU 版和 GPU 版能够对照；完成迁移后再逐项修正，并重新生成受影响的实验数据。

## P0 直接影响算法语义与结果正确性

### 1 深度字段的含义与更新方向不一致

`VertexState.states` 的注释是 `state -> minDepth`，但 `NaiveStateEngine` 等传播代码只在新深度大于旧深度时更新，实际保存的是当前发现的较大深度。论文也描述了“保留更大深度”的规则。

后续需要明确研究目标究竟是最短到达深度、最长受限深度，还是只记录顶点与自动机状态是否访问过。该选择会影响环上重复传播、收敛条件、消息数量和最大深度统计。

迁移阶段处理：GPU 基础版保留“更大深度才更新”的现有行为，不改变结果口径。

### 2 查询编号没有按数据集区分

`QueryMapper.scala` 中只有 LiveJournal 的 Q1 至 Q8 当前生效，LUBM 和 Patents 的映射被注释。使用相同 Q1 编号运行不同数据集时，当前代码仍会得到 LiveJournal 的正则表达式。

后续应把查询映射改为 `(dataset, queryId) -> regularExpression`，并从配置文件读取，避免靠修改源码和注释切换实验。

迁移阶段处理：保留当前映射；小图验证时直接传入原始正则表达式，例如 `c+`，避免 Q1 含义不明确。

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

原 GraphX 版在 `sendMsg` 中按“产生非空消息的边”调用本地计数器；这个计数器在 Spark 重算、多个 executor 和本地模式下都可能得到不同结果。新 DataFrame 版当前按本轮新增的 `(vertex, state, depth)` 状态行计数。因此，二者的 `Messages` 数值不能直接做一一相等的正确性断言。

后续应先确定论文所说的消息究竟是边消息、目标顶点消息、状态条目，还是传输字节数，再为 CPU/GPU 建立同一统计定义。

迁移阶段处理：保留 `Messages` 输出字段；CPU/GPU DataFrame 版采用完全相同的“新增状态行”口径。正确性对齐优先比较顶点数、边数、匹配顶点数、最终状态数以及深度统计。

### 6 GraphX 版本不能通过 Spark GPU 插件直接加速

GraphX 和 RDD 算子不在 NVIDIA Spark SQL GPU 插件的加速范围内。即使申请了 GPU，原 `main.Main` 仍然会在 CPU 上运行。

迁移阶段处理：原 GraphX 版本作为历史 CPU 基线；新增等价的 DataFrame 执行后端，再使用同一份 DataFrame 代码做 CPU/GPU 对照。必须通过 Spark 的 GPU explain 日志和 `nvidia-smi` 利用率证明核心算子确实进入 GPU。

## P2 影响维护性与论文表述一致性

### 7 README 中的状态字段说明已经过时

README 仍写 `states` 和 `sources`，当前 `VertexState` 实际字段是 `states` 和 `frontier`。这会让读者误以为系统保留了路径起点集合。

后续应根据最终确定的结果语义更新 README、论文中的数据结构描述和示例。

迁移阶段处理：不改旧 README，等 GPU 版结果语义确认后统一修订。

### 8 当前结果更接近匹配顶点统计而非完整源点目标点对

当前实现给所有顶点放入初始自动机状态，但状态记录中没有保留 source id，最终主要统计到达接受状态的顶点数。它与严格的 all-pairs RPQ 结果对集合并不完全相同。

后续应明确论文采用的是单源、指定起点集合、匹配顶点集合还是源点目标点对语义。如果要与 cuRPQ 的 all-pairs RPQ 对比，需要在状态中加入 source id 或采用等价的批处理表示。

迁移阶段处理：GPU 基础版先复现当前匹配顶点口径，不在迁移过程中扩展为 all-pairs。

## 建议修复顺序

1. 先完成小图上的 GraphX CPU、DataFrame CPU、DataFrame GPU 结果对齐。
2. 明确 RPQ 结果语义和深度语义，建立手工可验证的正确性测试。
3. 将查询编号改为按数据集配置。
4. 统一计时与消息统计边界。
5. 完善 CPU、Spark 和 GPU 内存统计。
6. 更新 README 与论文对应描述。
7. 如研究目标需要，再扩展到单源或 all-pairs RPQ，以及更多 GPU 引擎策略。
