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

系统首先将用户输入的 RPQ 查询解析为抽象语法树（AST），随后构建对应的 **NFA 自动机**。在执行阶段，每个图顶点维护当前可达的自动机状态，并通过 Pregel 迭代机制在图中传播状态，最终得到满足路径表达式的结果节点。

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
| --- | ----------- |
| a   | 边标签         |
| ab  | 路径连接        |
| a|b | 路径选择        |
| a*  | Kleene Star |
| a+  | 一次或多次       |
| a?  | 可选          |
| ()  | 分组          |

解析结果会生成 AST，例如：

```
(b/e)+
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
```

系统基于 **GraphX Pregel API** 实现 RPQ 查询执行。

每个顶点维护一个状态：

```
VertexState
```

包含：

```
states  : 当前可达 NFA 状态集合
sources : 路径起点集合
```

执行流程：

1. 初始化顶点状态
2. 根据 NFA transition 沿图边传播状态
3. 在每次 Pregel iteration 中合并消息
4. 直到状态不再变化

最终到达 **NFA final state** 的顶点即为匹配结果。

---

# 4 数据结构定义

## VertexState

```
case class VertexState(
  states: Set[Int],
  sources: Set[Long]
)
```

含义：

* states：当前顶点可达的 NFA 状态
* sources：路径起始顶点

---

## Message

```
case class Message(
  states: Set[Int],
  sources: Set[Long]
)
```

用于 Pregel 迭代中的消息传递。

---

# 5 实验指标统计

系统提供实验统计模块，用于记录查询执行过程中的性能指标。

主要包括：

* Execution time
* Pregel message count
* Iteration number
* Active vertices

相关文件：

```
metrics/IterationMetrics.scala
utils/MessageCounter.scala
utils/ExperimentLogger.scala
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

系统当前主要使用 **LUBM 图数据集**进行实验。

数据格式：

```
srcVertexId  dstVertexId  label
```

示例：

```
12 45 b
45 67 d
```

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

