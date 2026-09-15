# GraphPathQuery

GraphPathQuery 是一个基于 **Apache Spark GraphX** 实现的分布式图查询原型系统，用于支持 **Regular Path Query（RPQ，正则路径查询）** 在大规模图数据上的执行与实验评估。

系统通过将 RPQ 查询表达式转换为 **非确定有限自动机（NFA）**，并利用 **Pregel 迭代消息传递模型** 在图结构上进行状态传播，从而实现路径模式匹配查询。该系统主要用于研究 **分布式图查询执行机制与性能分析**。

本项目作为毕业设计的一部分，实现了一个完整的 **RPQ 查询执行 pipeline**，包括查询解析、自动机构建、图计算执行以及实验指标统计等模块。

---

# 系统整体架构

RPQ 查询的执行流程如下：

```
RPQ Query
   ↓
Query Parser
   ↓
AST (Abstract Syntax Tree)
   ↓
NFA Construction
   ↓
GraphX Execution Engine
   ↓
Query Results + Metrics
```

系统首先将用户输入的 RPQ 查询解析为抽象语法树（AST），随后构建对应的 **NFA 自动机**。当前 DataFrame CPU/GPU 主线以及六个同步 GraphX 引擎 `naive`、`labelindex`、`delta`、`frontier`、`hybrid`、`optimized` 都在图与 NFA 的乘积状态空间中传播 `(source, vertex, state)`，最终得到满足路径表达式的 `(source, target)` 结果对。已作废的 `async` 和独立的 GraphFrames 实验入口不属于这次语义迁移范围。

---

# 项目目录结构

项目源码位于：

```
src/main/scala
```

整体结构如下：

```
graph-query-project
│
├── main
│   └── Main.scala
│
├── query
│   ├── Query.scala
│   └── QueryParser.scala
│
├── automaton
│   ├── NFA.scala
│   ├── NFAConstructor.scala
│   └── NFAPrinter.scala
│
├── engine
│   └── NaiveStateEngine.scala
│
├── model
│   ├── VertexState.scala
│   └── Message.scala
│
├── metrics
│   └── IterationMetrics.scala
│
├── utils
│   ├── GraphLoader.scala
│   ├── MessageCounter.scala
│   ├── ExperimentLogger.scala
│   ├── GraphStats.scala
│   ├── IterationStats.scala
│   └── Metrics.scala
│
├── config
│   └── Config.scala
│
└── legacy
    └── PathQuery.scala
```

---

# 核心模块说明

## 1 Query Parser（查询解析模块）

该模块负责解析用户输入的 RPQ 查询表达式，并构建 **抽象语法树（AST）**。

主要文件：

```
query/QueryParser.scala
```

当前支持的 RPQ 运算符包括：

| 运算符 | 含义          |
| --- | - |
| a   | 边标签         |
| ab  | 路径连接        |
| a|b | 路径选择        |
| a*  | Kleene Star |
| a+  | 一次或多次       |
| a?  | 可选          |
| ()  | 分组          |

解析结果会生成 AST，例如：

```
(b|e)+
```

对应 AST：

```
Plus
  Union
    Label(b)
    Label(e)
```

---

# 2 NFA 构建模块

该模块将 AST 转换为 **非确定有限自动机（NFA）**。

主要文件：

```
automaton/NFA.scala
automaton/NFAConstructor.scala
automaton/NFAPrinter.scala
```

NFA 包含以下组成：

* start state（初始状态）
* final states（接受状态）
* transitions（状态转移）
* epsilon transitions（ε转移）

例如查询：

```
bd
```

生成的 NFA：

```
Start state: 0
Final state: 3

0 --b--> 1
1 --ε--> 2
2 --d--> 3
```

---

# 3 Graph Execution Engine

该模块负责在图上执行 NFA 状态传播。

主要文件：

```
engine/NaiveStateEngine.scala
engine/LabelIndexEngine.scala
engine/DeltaEngine.scala
engine/FrontierEngine.scala
engine/HybridEngine.scala
engine/OptimizedEngine.scala
```

`main.Main` 是六个同步 GraphX 引擎的统一入口；`main.GpuMain` 是标准
all-pairs RPQ 的 DataFrame CPU/GPU 共用入口。

DataFrame 主线维护乘积图状态：

```
(source, vertex, nfaState, shortestDepth)
```

其中 `source` 始终随消息传播，因此两个不同起点到达同一终点时仍然是
两个不同的 RPQ 答案对。

执行流程：

1. 每个顶点以自身作为 source，初始化 NFA 的起始 ε-闭包
2. 根据 NFA transition 沿图边传播状态
3. 按 `(source, vertex, nfaState)` 去重，只传播首次发现的状态
4. 直到没有新乘积图状态，或达到显式的 `maxIterations` 安全上限

最终到达 **NFA final state** 的 `(source, vertex)` 即为标准 all-pairs
RPQ 结果。若达到 `maxIterations` 时仍未收敛，程序会明确警告结果可能不完整。

---

# 4 数据结构定义

## DataFrame all-pairs 状态

```
source  : 路径起点
v       : 当前顶点
state   : 当前 NFA 状态
depth   : 首次到达该乘积图状态的最短路径长度
```

六个同步 GraphX 引擎统一使用 `AllPairsVertexState(states, frontier)`，其中
Map 的 key 为 `(source, nfaState)`；它们已经与 DataFrame 主线按答案对和
最短深度完成小图语义对齐。各引擎保留的执行差异如下：

* `naive`：直接查询 NFA 转移并使用 frontier 传播的正确性基线；
* `labelindex`：使用标签转移矩阵，每轮检查全部历史状态；
* `delta`：使用分布式 RDD join，所有顶点参加 join，只传播新增状态；
* `frontier`：在 `delta` 基础上先过滤无新增状态的顶点，再执行 join；
* `hybrid`：标签转移矩阵、frontier 与本地 ε-闭包缓存；
* `optimized`：在 `hybrid` 基础上显式广播 ε-闭包缓存。

这些名称现在表示不同执行策略，不再表示不同 RPQ 语义。旧的
`VertexState` 只由尚未迁移或已作废的历史辅助代码使用。

---

## 查询编号

```
QueryMapper.map(datasetPath, query)
```

Q1 至 Q8 会根据文件名中的 `lubm`、`livejournal` 或 `patents` 选择对应
查询表；其他输入按原始正则表达式解析。无法识别数据集的 Q 编号会直接报错，
不再默认套用 LiveJournal 查询。

---

# 5 实验指标统计

系统提供实验统计模块，用于记录查询执行过程中的性能指标。

主要包括：

* Execution time
* 新增乘积图状态数（Messages）
* Iteration number
* all-pairs 结果对数量
* 匹配起点/终点数量
* 最短见证路径深度

相关文件：

```
metrics/IterationMetrics.scala
utils/MessageCounter.scala
utils/ExperimentLogger.scala
utils/AllPairsExperimentLogger.scala
```

示例输出：

```
Vertices: 207426
Edges: 586016
Match vertices: 0
Active vertices: 207426
Pregel message updates: 0
Execution Time(ms): 81335
```

---

# 6 数据集

查询引擎当前只接受显式带标签的三列图数据。

数据格式：

```
srcVertexId  dstVertexId  label
```

示例：

```
12 45 b
45 67 d
```

原始无标签图必须先在独立预处理流程中转换成三列 labeled 数据；查询引擎
内部不再根据顶点编号生成伪标签。

---

# 7 构建与运行

编译项目：

```
sbt assembly
```

运行实验：

```
scripts/run_experiments.sh
```

结果会输出到：

```
results/
```

---

# 项目研究目标

本系统的目标是构建一个可扩展的 RPQ 查询实验平台，用于研究：

* 正则路径查询执行策略
* Pregel 图计算模型下的状态传播机制
* 分布式图查询性能分析

该系统可以作为 **图数据库查询优化研究的基础平台**。
