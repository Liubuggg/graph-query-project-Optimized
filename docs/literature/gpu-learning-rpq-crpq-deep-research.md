# 面向大规模图数据的 GPU 与智能化 RPQ/CRPQ：性能内核已经出现，优化证据仍有断层

## 1. 摘要

本报告围绕三个冻结的 Research Questions，调研 GPU、multi-GPU 与 CPU–GPU heterogeneous 平台上的 Regular Path Query（RPQ）和 Conjunctive Regular Path Query（CRPQ）处理，并评估 Machine Learning（ML）与 Large Language Model（LLM）在其查询生命周期中的真实作用。调研首先完整分析了作者本科论文及其 GraphX 原型 DFI-RPQ，再逐页核读 SIGMOD 2026 已接收作者版 cuRPQ，随后从 GPU RPQ/CRPQ、GPU 数据库与图计算邻近技术、Learned Query Optimization、LLM for Graph Databases、批评与可复现性五个视角开展宽搜、窄搜和引用链追踪。核心判断是：截至 2026-09-07，cuRPQ 是本次检索唯一满足“以 GPU 为主要执行设备、直接实现标准 endpoint-pair RPQ，并进一步支持 CRPQ”的正式工作；在其之前存在 FPGA RPQ、GPU transitive closure、GPU recursive relational algebra、GPU multi-way join、GPU subgraph matching 和 out-of-core graph processing，但这些不能被等同为 GPU RPQ。cuRPQ 证明了 all-pairs 并行度、分段 visited set 和 CPU–GPU 并发物化可以把 GPU 用于这一任务，但其极大加速比主要发生在 CPU baseline timeout/OOM、单源 GPU 利用不足、结果规模达十亿至万亿对等有界条件下，且公开作者版没有给出完整 artifact 与三 GPU 硬件说明。另一方面，已有 RPQ/CRPQ planning、cardinality/cost estimation 主要仍是统计、采样和规则驱动；learned estimator 的直接证据集中在 conjunctive RDF/KG 或 subgraph query，不含 Kleene closure 和 GPU memory peak；LLM 的直接证据集中在 text-to-Cypher/SPARQL 和 SQL 优化辅助。因而最适合硕士研究的结合点不是让 LLM 控制 CUDA kernel，而是以确定性语义与计划空间为边界，用轻量模型预测 RPQ cardinality、memory peak、traversal/plan/operator choice，并保留强规则 baseline、fallback 和实际执行验证。

## 2. 三个 Research Questions

**RQ1：GPU RPQ/CRPQ 的技术路线与瓶颈。** 现有 GPU 或 GPU-related 技术如何把 automata-based RPQ、product-graph traversal、all-pairs enumeration 和 CRPQ join 映射到 GPU；它们分别缓解 parallelism、irregularity、visited set、materialization、memory capacity 和 heterogeneous scheduling 中的哪些瓶颈？

**RQ2：Machine Learning 与 LLM 能否真正改善 RPQ/CRPQ。** 在 query interface、logical optimization、cost/cardinality estimation、physical execution、operations/feedback 五层中，哪些已有直接证据，哪些仅有可迁移的邻近证据，哪些仍是研究设想？

**RQ3：GPU 与智能优化结合后的硕士选题空间。** 在正确性、训练数据、硬件、实现成本和一年周期的约束下，哪些问题能够形成可验证、可复现、风险适中的硕士课题？

## 3. 本科毕设与 cuRPQ 的基线分析

### 3.1 DFI-RPQ 的实际执行模型

本科论文 [59] 把正则表达式经 AST 与 Thompson construction 编译为含 ε-transition 的 NFA；执行时不显式构造完整 product graph，而是在 GraphX/Pregel 上按需传播 `(graph vertex, automaton state, depth)`。每个 `VertexState` 含累计 `states` 与本轮 `deltaStates`；图以 `VertexRDD/EdgeRDD` 和 triplet view 组织，`EdgePartition2D` 负责边划分，自动机的 ε-closure、label dictionary 与 transition table 预计算后广播。

DFI-RPQ 不是一个单独剪枝，而是三层组合：第一，Delta propagation 只扩展本轮新增或“更优”的状态；第二，Frontier control 只调度产生增量的活跃顶点；第三，LabelIndex 把字符串标签匹配改为 `(automaton state,labelId) -> next states` 查表。候选状态在发送前依据目标顶点已有状态做过滤；同一 `(v,q)` 只保留一个深度记录。论文中的 Naive、Delta、Frontier、LabelIndex、DFI-RPQ 五个引擎共享 GraphX 底座，GraphFrames 0.11.0 是 DataFrame/Pregel 外部对照。

实验使用 4-core CPU、8 GB RAM、Spark 3.5.1、Scala 2.12、Java 8 和 local mode，JVM heap 限为 3 GB。数据为截取/转换后的 LiveJournal（493,681 vertices、1,000,000 edges、3 labels）、LUBM（207,426 vertices、586,016 edges）和 Patents（778,092 vertices、1,000,000 edges、单标签），每类自行构造约 7–8 个查询。论文报告 DFI-RPQ 在 LUBM 多数查询相对 Naive 降低约 30%–50% 时间，Patents 的最优方法相对 Naive 约 1.5–3×，而 LiveJournal 上 Delta 或 LabelIndex 有时优于组合方案，说明组合机制存在维护开销。记录指标含 wall-clock time、messages、active vertices、frontier、states、depth、JVM heap；没有强 scaling、真实多机 network bytes、端到端 materialization 或 GPU 指标。

### 3.2 DFI-RPQ 的正确性与实验边界

论文声称各引擎的匹配顶点数、状态总数、路径计数和最大深度一致，能说明这些实现对当前测试实例保持内部一致，却不能单独证明标准 RPQ 语义。当前代码与论文还存在四个 P0/P1 问题：

1. 同一 `(v,q)` 采用“更大 depth 才更新”，在有环图上会持续增长直至人工 max-iteration；标准 walk-semantics endpoint-pair RPQ 只需记录 reachability，最大深度既不是 longest simple path，也不是语义所需量。
2. 所有顶点初始化 NFA start state，而状态中没有 source id，最终主要统计接受状态顶点；这更接近 all-sources 的 endpoint union，不是 cuRPQ 的 distinct `(source,target)` all-pairs relation。
3. Spark lazy evaluation 使部分结束计时发生在最终 action/materialization 之前；GraphX、DataFrame 与 GPU 若使用不同 action 边界，速度比较无效。
4. `Messages` 在 GraphX 中接近“产生非空消息的边调用”，迁移版按新增状态行计数；`Runtime.getRuntime` 只见 driver JVM heap，不见 executor RSS、off-heap、shuffle、GPU pool 或 peak VRAM。

因此，DFI-RPQ 经验能作为传播机制原型，但 GPU 迁移前必须先冻结语义：single-source、source-set 还是 all-pairs；输出 endpoint pairs 还是 paths；walk/trail/simple/shortest；是否允许 length bound。随后以小图 exhaustive reference evaluator 建立 differential tests，并统一 load、preprocess、H2D、kernel、D2H、materialization 与 end-to-end 计时。

### 3.3 cuRPQ 的问题定义、架构与主要机制

cuRPQ [1] 定义 RPQ 输出为存在一条标签串属于正则语言的路径所连接的 distinct `(start,end)` pairs，覆盖 single-source 与 all-pairs；CRPQ 是多个 RPQ atoms 的 conjunction，以 query graph homomorphism 组合 atom relations。它不枚举全部路径，也不采用 simple-path semantics。系统把 query 解释为 automata-based plan，并允许 reverse、loop-cache、start-in-the-middle 等 WavePlan 变体；执行层逐 atom 处理，GPU 探索 RPQ，CPU 并发物化为 Labeled Grid Format（LGF）slices，随后以 cuMatch 式 WCOJ 连接 CRPQ。

其三个核心机制互相咬合：

- **Hop-limited level-wise DFS（HL-DFS）**：在一个固定 static-hop 的 Traversal Group（TG）内做 DFS，边界处保存 checkpoint，再产生 expansion-TG；priority queue 优先更深 TG。它保留 DFS 的局部小栈，同时让跨 TG 的推进更像 level-wise/BFS，以较短路径更早命中 `(v,q)` 并减少无效深探。
- **On-demand segment pooling**：把预分配 GPU segment buffer 切成 block-width bitmap。visited segment 以 `(start vertex, automaton state,column block)` 为 key，checkpoint segment 保留 hop 边界，bridge segment 在 sub-TG partitioning 后维持 cut-set 连续性；TG 及其 descendants 结束后归还池。
- **Batch-Incremental Materialization（BIM）**：GPU threads 把结果写入 chunked unified result（UR）buffer；buffer 满时暂停/切换，D2H 后由 CPU 按 block 逐步构造 LGF slices。双 UR buffer 与 CUDA streams 重叠 exploration、transfer 和 CPU materialization，避免把十亿至万亿结果全部留在 VRAM。

LGF 按 source/destination/edge-label 三维 block-grid 划分邻接数据，使 slice 可按需从 disk/main memory 装入 GPU，也让 atom result 直接成为后续 traversal/WCOJ 可消费的图结构。对于 CRPQ，optimizer 根据 WCOJ variable order 决定每个 atom 需要的 out/in direction；必要时只探索一次并同时物化两个方向，或对 slice transpose。

### 3.4 cuRPQ 性能数字应如何解读

作者版实验使用 dual-socket AMD EPYC 7302（共 32 physical cores）、1 TB DDR4、4×6.4 TB PCIe SSD RAID-0、NVIDIA A100 80 GB、CUDA 11.6。cuRPQ 默认仅划 24 GB buffer（2 GB input、20 GB segment、2 GB UR）；DuckDB 1.2.2 与 Umbra 使用全部 CPU/RAM，cold cache；Ring-RPQ 是 in-memory，排除 graph loading。RPQ 使用 LDBC SNB SF=1/10（4.0M/22.4M 与 35.5M/219.4M vertices/edges）及 StackOverflow 6-month/1-year snapshots；Q1–Q10 多为 recursive patterns。LDBC SF=10 的 Q7 输出达 2.4 trillion pairs。CRPQ 的五个 workload 从 LSQB conjunctive patterns 修改而来，不是原 benchmark 原样复用。

所谓 4,945× 是 LDBC SF=1 的 Q6，比较 cuRPQ 与 DuckDB；115× 是同条件与 Umbra；269× 是 LDBC SF=1 Q7 与并行扩展后的 Ring-RPQ。CRPQ 的 420× 为 SF=1 CQ1 对 DuckDB，23.2× 为 SF=1 CQ5 对 Umbra；SF=10 仅在 CQ4 可比较时分别为 20.7× 与 5.9×。这些是最大值，不是 geometric mean，且大量 CPU cells 为 timeout（1 hour）、OOM 或 wrong answer；Ring-RPQ 允许 3% 漏答阈值，超过才标 W.A.。small-batch SF=0.1 Q1 中，cuRPQ single-source 因只有一个 thread block 反而慢于 DuckDB；到 128 sources 才报告 9.2×，说明 GPU 优势来自 all-pairs/batch parallelism 而非所有 RPQ。

消融结果较有解释力：HL-DFS 在 static-hop=2 时可通过 expansions 到 6 hops 且 0% error，Naive-DFS 即使 static-hop=40 仍有 7.1% error；segment pooling 在 batch=4096 下把 Q4 visited memory 做到比 64-thread Ring-RPQ 低 180×，但 Q5/Q7 逼近 20 GB buffer。BIM 在 SF=10 CQ1 把 peak main memory 从 92.9 GB 降到 47.3 GB，CPU materialization（205.75 s）远重于 GPU exploration（46.9 s），98.8% overlap 才掩盖该瓶颈。segment buffer 从 60 GB 降到 10 GB 时 Q5 从 143.4 s 增至 177.9 s；过大 UR buffer 也因更多 temporary slices 与 scattered writes 变慢。

作者报告三 GPU 在 Q1/Q2/Q7 上约 2.4–2.9×，方式是把 base-TG batches 分发到多 GPU；但同一实验设置只描述“一张 A100 80 GB”，没有交代三 GPU 的型号、互连、主机内存共享、I/O 路径或是否包含聚合。因此它证明实现存在 multi-GPU batch parallel path，但不足以支持跨节点 distributed GPU 或通信感知扩展结论。作者版也未报告 dynamic graph、persistent streaming、online learned optimizer、energy/cost，亦未在 arXiv/ACM 页面提供可复现实验 artifact。其 future work 只明确提到 length constraint 与 word-equality/prefix/suffix extension。

## 4. 检索方法和纳入标准

检索截止日为 2026-09-07。第一阶段先完整读取两份本地材料；Word 文档以 OOXML-aware paragraph/table extraction 加全页渲染核对，cuRPQ 以 layout-preserving text extraction 加 16 页逐页渲染核对。第二阶段按五个独立视角检索：A 为 GPU RPQ/CRPQ、property path、product graph 与 cuRPQ 引用链；B 为 GPU traversal、recursive query、transitive closure、WCOJ、out-of-core、heterogeneous 与 multi-GPU；C 为 learned cardinality/cost/plan/resource/hardware tuning；D 为 text-to-Cypher/GQL/SPARQL、LLM optimizer 与 database agent；E 反向搜索 wrong answer、OOM、timeout、unfair baseline、missing transfer/materialization/training cost。每个视角先用主题组合宽搜，再按系统名、作者、数据集、DOI 和 cited/citing network 窄搜。

纳入条件是：题名与作者可在 publisher、conference、DBLP、Crossref、arXiv 或机构作者版至少一处确认；正文结论只能使用 abstract 或 full text 可定位证据；性能数字必须能恢复 dataset、query、hardware、baseline、timeout/OOM 与 materialization 边界。只有 metadata 的付费文献只支持存在性陈述。排除 GNN training/inference acceleration、只做 graph embedding/link prediction、没有图查询执行对象的 GPU analytics，以及只有 marketing claim 的产品页。对“未发现”只给检索范围内的保守结论，不声称数学意义上的不存在。

全文用四级证据标签：`直接证据` 直接研究 RPQ/CRPQ；`强邻近证据` 的计算结构与迁移接口清楚；`弱邻近证据` 仅给一般启发；`研究设想` 尚无直接实证。核心 corpus 与补充 corpus 的条目、证据位置和元数据见第 6、8、9、10 节及参考文献。

## 5. 初学者所需的最小 RPQ/CRPQ 背景

RPQ 在 edge-labeled directed graph 上接受 regular expression `r`，返回存在一条 walk、其 label word 属于 `L(r)` 的 endpoints。把 `r` 编译为 ε-NFA/DFA 后，标准求值是 data graph 与 automaton 的 product graph reachability：product vertex 是 `(v,q)`，仅当 data edge label 与 automaton transition 一致时扩展。对于 endpoint-pair semantics，同一 source 下的 `(v,q)` visited 一次即可；它与“枚举所有符合路径”完全不同。

必须同时固定四个语义轴：一是 source/target 是否常量（boolean、single-source、all-pairs）；二是输出 nodes/pairs、one witness、all paths 还是 count；三是 walk、trail、simple、shortest 等 path mode；四是 set/bag 与 zero-length path。标准 RPQ 的 walk endpoint-pair evaluation 可借 product graph polynomially 完成，而 regular simple path evaluation 在一般情形会显著更难 [3–5]。CRPQ 则用共享变量把多个 RPQ atoms 合取；先完全物化每个 atom 再 join 是一种执行法，不是语义定义。atom materialization 可能远大于最终 join output，因此 atom ordering、direction、factorization 与 WCOJ 很关键 [9,23,24]。

从计划角度，automata-based traversal 将 graph access 与 automaton transition pipelined，适合 selective/single-source；algebra-based execution 把 concatenation、union、closure 表成 joins/unions/fixpoint，能复用 DBMS optimizer，但中间 relation 易爆炸。WavePlan [6] 把 forward/reverse、loop cache、start-in-the-middle 和 partial materialization 纳入统一 automata plan；Pang 等 [8] 又把 materialized view selection 与 AODC plans、Monte Carlo cardinality 结合；2026 年 unified CRPQ framework [9] 用 hypergraph 与六类 operators 把 RPQ 内部计划和 atom join planning 联合起来。学习模型若不以这些语义正确的 plan space 为边界，只会生成不可验证动作。

## 6. GPU RPQ/CRPQ 领域地图

### 6.1 结论先行：直接路线仍很窄，组件路线已经很宽

本次检索没有发现早于 cuRPQ、同时满足“标准 RPQ endpoint-pair semantics、一般 regular expression/NFA、GPU 为主要探索设备”的正式论文。一个很有力的反向证据是 2025 年 LARPQ：它已把 single-source 2-RPQ 写成稀疏线性代数，却使用 CPU SuiteSparse:GraphBLAS，并把 GPGPU 实现明确列为 future work [12]。因此，cuRPQ 可谨慎称为**本次检得的首个直接 GPU RPQ/CRPQ framework**，但不能称为首个并行、分布式、异构或专用硬件 RPQ：2019 年已有 FPGA RPQ，Moctopus（2024）与 PimBeam（2025）也已在 PIM 上直接处理 batch RPQ [13,14,60]。

领域可按五条线理解：

1. **Automata/product traversal（直接证据）**：cuRPQ 以 NFA state 与 graph vertex 的同步扩展作为执行内核；Ring-RPQ、LARPQ、RPQ-matrix 是 CPU 语义同族。
2. **Algebra/fixed point（强邻近证据）**：GPUJoin、GPUlog、column-oriented GPU Datalog（论文实现名 FVLOG）、MNMGDatalog 把 transitive closure/Datalog 的 `full–delta–new`、join、dedup、materialization 搬到 GPU [18–21]。它们尚未提供完整的 label-regex-product-state RPQ 接口。
3. **Sparse linear algebra（强邻近证据）**：GraphBLAST 的 masked SpMV/SpMSpV、push/pull 与 complement visited mask 可承载 product graph traversal，但该系统自身没有 RPQ benchmark [22]。
4. **CRPQ join（直接语义、强邻近内核）**：cuRPQ 物化 RPQ atoms 后做 WCOJ；cuMatch 与 GPU LFTJ/AMHJ 提供 GPU set-intersection、多谓词 join、partition/scheduling/fusion [23,24]。
5. **容量与异构（强/弱邻近证据）**：INFINEL 解决不可预测大输出，GFlux 做 SSD–GPU multi-hop，Subway/Scaph/HyTGraph 减少 out-of-core transfer；MNMGDatalog 展示多节点多 GPU recursive relation [21,25–29]。

### 6.2 核心 Evidence Matrix

表中“all-pairs”均指返回 distinct endpoint pairs，不指 all-path enumeration；“代码”只按检索日可见 artifact 判断。

| 论文/系统 | 年份、venue | 相关等级；语义 | source 范围；范式/平台 | traversal、frontier、visited | layout、materialization、join | ML/LLM | 数据、baseline、主要证据 | 成本、代码与局限；证据强度 |
|---|---|---|---|---|---|---|---|---|
| **cuRPQ** [1] | 2026, PACMMOD/SIGMOD | `直接证据`；walk endpoint-pair RPQ/CRPQ | single-source、source batch、all-pairs；A100 + CPU，另报 2–3 GPU | WavePlan；HL-DFS；TG priority queue；按 `(source,q,column)` 分段 visited/checkpoint/bridge | LGF；双 UR buffer；CPU BIM；atom relation 后 WCOJ | 无 | LDBC SF1/10、StackOverflow、改造 LSQB；DuckDB/Umbra/Ring-RPQ；峰值 4,945×/115×/269× 仅见 §3.4 条件 | 无训练；未见公开 artifact；small single-source 更慢；baseline 有 timeout/OOM/W.A.；3-GPU 硬件缺失。**高** |
| **Ring-RPQ** [7] | 2024, VLDBJ | `直接证据`；CPU RPQ | source/all-pairs；compact automata traversal | ring/wavelet-tree index 上 product traversal | endpoint relation；无 CRPQ WCOJ | 无 | cuRPQ 的直接 CPU automata baseline；作者为 cuRPQ 自行并行化 sources | 开源/版本需逐实验固定；部分 cuRPQ query 返回错误。**中高** |
| **LARPQ** [12] | 2025, LSGDA | `直接任务`、非 GPU | single-source/single-destination 2-RPQ；CPU GraphBLAS | graph automaton × NFA 的 BFS-style synchronous steps | Boolean sparse matrices；无 CRPQ | 无 | 与 RPQ-matrix/LAGraph 比较；GPU 明列 future work | 可迁移性强，但不是 GPU 先例。**高（边界证据）** |
| **Moctopus / PimBeam** [13,14] | 2024 DAC；2025 TPDS | `强邻近`：任务直接、平台不同 | batch RPQ；UPMEM/PIM + CPU | PIM filtering、dynamic partition、matrix/beam-like plans | PIM-local data/CPU coordination；无 CRPQ | 无 | 证明硬件加速 RPQ 早于 cuRPQ | PIM memory/ISA 与 CUDA 不同，不能直接作 GPU baseline。**中高** |
| **GPUJoin** [18] | 2023, USENIX ATC | `强邻近`；TC/Datalog reachability | all-pairs closure；单 A100 | semi-naive iterative hash join；`full/delta/new`；sort/unique | relation tuples；fusion；pinned/UM variants | 无 | 19 图；Soufflé/cuDF；报告 OOM；最高数字只在论文具体实例有效 | 代码公开；无 labels/NFA/CRPQ。**高** |
| **GPUlog / FVLOG** [19,20] | 2025 ASPLOS/AAAI | `强邻近`；recursive Datalog | closure/SG/CSPA；H100/A100/MI 系列 | HISA/range probing、temporal materialization、eager buffer；columnar fixed point | materialized tuples/columns；merge 与 join 常占主时 | 无 | REACH closure 可达 1.91B tuples；与 GPUJoin/cuDF/Soufflé；报告 OOM | artifact/仓库可追；输入 transfer 口径不总是完整。**高** |
| **MNMGDatalog** [21] | 2025, ICS | `强邻近`；recursive relation | 1–32 GPU、multi-node | local fixed point + owner partition；GPU 内去重 | CUDA-aware MPI all-to-all 与 local materialization | 无 | Polaris 4×A100/NVLink/node；TC/SG/WCC/CSPA；拆测通信 | 最接近 distributed GPU RPQ 的骨架，但无 regex automaton/CRPQ。**高** |
| **GraphBLAST / Gunrock** [22,30] | 2022 TOMS；2017 TOPC | `强邻近`；BFS/graph analytics | 主要单 GPU | advance/filter；push/pull；bitmap/mask visited；load balancing | CSR/CSC、sparse algebra；不物化 RPQ endpoints | 无 | 多真实图与 GPU/CPU graph baselines | 明确排除 disk→RAM、常排除 H2D；不是 RPQ。**高（机制）** |
| **cuMatch / GPU WCOJ** [23,24] | 2025 PACMMOD；2014 ADMS | `强邻近`；有限 subgraph/CQ | 单 GPU | intersection scheduling、partition、fusion | memory-efficient WCOJ、多谓词 join | 无 | complex patterns；对 CPU/GPU baselines | 不处理 arbitrary-length path atom；可作为 CRPQ join backend。**中高** |
| **INFINEL** [25] | 2024, PPoPP | `强邻近`；large-output graph query | A100 + host/SSD | chunk allocation、kernel stop/restart | segmentation + double-buffer drain；142.5GB–2.0TB 输出案例 | 无 | triangle listing；相对 conventional two-phase 最高 31.5× | artifact 可用；任务不是 RPQ。**高（输出管线）** |
| **GFlux** [26] | 2025, ICDE | `强邻近`；out-of-memory multi-hop | SSD + CPU + GPU | partition scheduling、dynamic buffers | trillion-edge multi-hop result pipeline | 无 | 正式元数据可核验；本次未取得足够分项实验细节 | 不引述无条件 speedup；不是一般 regex。**中** |
| **Subway/Scaph/HyTGraph** [27–29] | 2020–2023 | `弱邻近`；out-of-core analytics | CPU–GPU heterogeneous | active SubCSR、value-driven scheduling、filter/compact/zero-copy choice | 分区搬运、streams overlap | 无 | BFS/SSSP/CC 等；各自包含部分 transfer ablation | active vertex 必须提升为 `(v,q)` 才能迁移；预处理口径不一。**中** |
| **Pang CRPQ planner** [9] | 2026, PVLDB | `直接证据`；CRPQ planning，非 GPU | CPU MillenniumDB/Neo4j | hypergraph；TI/KC/SJ/UNION/INV/SCAN | 联合 RPQ 内部规划与 atoms join | 无 | 正式 CRPQ workload/plans | 是 cuRPQ “逐 atom→WCOJ”必须面对的强计划 baseline。**高** |
| **LMKG/GNCE/SUBLIME** [31–33] | 2022–2026 | `强邻近`；BGP CE / subgraph selector | CPU/GPU 训练，DB 推理 | 非 RPQ traversal | 非 RPQ materialization | 小型 DNN/GNN/selector；无 LLM | q-error/estimator latency；SUBLIME 报 portfolio 吞吐/coverage | 不含 Kleene closure 或 VRAM peak。**高（边界）** |

### 6.3 当前成熟度

- **单 GPU all-pairs RPQ/CRPQ**：已经有完整系统原型，但证据基本由 cuRPQ 单点支撑，尚缺独立复现与同平台竞争实现。
- **single-source GPU RPQ**：语义可做，未证明普遍值得；cuRPQ 的反例说明一个 source 常不足以占满 GPU。
- **multi-GPU RPQ**：仅有 cuRPQ 单机 batch 分发的有限报告；硬件与通信信息不足。
- **distributed GPU RPQ/CRPQ**：`[证据不足：目前仅发现邻近的 multi-GPU Datalog 和分布式 CPU RPQ，尚不能确认该方向已经形成独立研究路线]`。
- **dynamic/persistent GPU RPQ**：Pacaci、LM-SRPQ、DRPQ 是 CPU streaming 直接证据；GPU 增量维护仍是空白 [11,15,16]。
- **learned/LLM GPU RPQ optimizer**：`[证据不足：未发现直接工作]`。
- **path-aware extensions**：同组后继 cuRPQ+ 已把 length、word-equality、prefix/suffix 约束加入 GPU demo [61]；它扩展原系统，但不是独立复现，也不填补 learned optimizer 空白。

## 7. GPU 执行的核心瓶颈与技术分类

### 7.1 从 regex 到 GPU work item

最自然的 work item 是 `(source-id, vertex-id, automaton-state)`；single-source 可省 source-id，all-pairs 不能。每次扩展需同时访问当前 automaton transitions 与相应 label adjacency。显式建完整 product graph 会产生 `|V|×|Q|` states 和最多 `|E|×|δ|` 候选边，通常不可接受；正确做法是按 frontier 隐式生成。ε-closure 应在 query compile 阶段消除/预计算，label 编码为整数，把 adjacency 按 label 与 direction 分片。

### 7.2 Traversal 选择不是一个固定答案

| 策略 | 优点 | GPU 风险 | RPQ 适用条件 |
|---|---|---|---|
| BFS / level-synchronous | 先短后长；visited 首次命中自然；frontier 易批量并行 | 每层 global synchronization；frontier 大小剧烈波动；高直径图 kernel 很碎 | single-source、短直径、需要 shortest witness；也适合作为正确性 baseline |
| 纯 DFS | 小局部栈、较少全局 frontier；可能快速深入 | 单 thread 深探导致严重 divergence；错误顺序会先占 visited，难以利用 GPU | 很少单独适用；局部子任务可以用 |
| HL-DFS / level-wise DFS | TG 内 DFS，hop 边界形成可调并行单元；平衡 locality 与 correctness | static-hop、TG 大小、queue priority 需调参；checkpoint/bridge 有内存成本 | cuRPQ all-pairs 核心；适合学习/规则选参 |
| push | 从 active product states 发散；frontier 稀疏时省工作 | hub 和热门 label 引起 skew/atomic contention | 低 active ratio、低平均 active degree |
| pull / direction optimization | dense frontier 时避免重复 push，未访问端主动找 predecessor | 需 reverse label index；NFA direction/ε 与 source identity 增复杂 | frontier 稠密、reverse layout 已驻留且查询允许反向计划 |
| hybrid | 分阶段切换 | switch cost、统计误差、双向索引显存 | 足够长/重复 workload；强规则或轻量 selector |

cuRPQ 的 HL-DFS 消融说明 traversal order 会影响正确结果是否在有限 segment/hop budget 内到达；这不是“DFS 大体更快”的证据，而是 traversal order、visited policy 与资源边界耦合。任何 learned selector 都必须以相同语义和无漏答为硬约束。

### 7.3 四类真正的 GPU 瓶颈

1. **Irregularity**：不同 `(v,q)` 的 matching degree 差异大；alternation、Kleene star、hub 与高频 label 造成 warp divergence 和 load imbalance。解决手段包括 edge/neighbor/warp/block 分级映射、degree binning、prefix-sum work allocation、TG splitting 和 work stealing。
2. **Synchronization 与 duplication**：BFS 每层同步；Datalog 每轮 join/unique；同一 product state 会由多个前驱抵达。bitmap 适合 dense state domain，hash/sorted tuple 适合 sparse all-pairs；原子 bit-test、block-local aggregation、sort/unique 各有 contention/排序成本。
3. **Capacity**：visited 理论上达 `sources×|V|×|Q|`；endpoint output 可达 `Θ(|V|²)`；CRPQ partial bindings 可更大。segment pooling、compressed bitmap、source batching、early join masks、CPU/SSD spill 和 streaming materialization 是必要设计，不是附加功能。
4. **Movement**：label slices、frontier、result chunks、join bindings 在 SSD–host–GPU 间搬运。Unified Memory 提供容量而非免费带宽；GPUJoin 中 pinned memory 比 UM 快 2.6–4.1×但更易 OOM，说明“可运行”和“快”是直接冲突 [18]。

### 7.4 All-pairs 与 CRPQ

All-pairs 的优势是 sources 可形成大量独立 TG，足以占满 GPU；代价是 source identity 使 visited/output 乘上 source 维。合理的并行轴依次是 source batch、automaton state、label slice、neighbor range；对低选择性 query 应控制 batch 以避免 output/visited 同时爆炸。

CRPQ 不等于“跑若干 RPQ 后随便 join”。共享变量决定 atom direction、source binding、可否 early semijoin 与 WCOJ variable order。完全物化 atoms 简单且与 cuMatch 接口清楚，但常让一个巨大的中间 atom 最终只贡献少量 bindings。Pang 2026 的联合 CRPQ plan space提示更强路线：把已有 binding 转成 source batch/visited mask，让后续 RPQ exploration 带选择性；或 interleave traversal 与 join。后者必须保持 fixed-point 单调性并证明不会漏解。

## 8. GPU 邻近技术及其可迁移性

| 邻近机制 | 来源 | RPQ/CRPQ 迁移接口 | 缺失环节 | 证据等级 |
|---|---|---|---|---|
| semi-naive `full/delta/new` | GPUJoin/GPUlog | tuple 变为 `(s,v,q)`；label join 产生 next delta | automaton、source batching、endpoint semantics | `强邻近证据` |
| HISA/sorted range index、columnar relation | GPUlog/FVLOG | 按 `(q,label,key)` 探测；WCOJ ordered domain | label-aware physical design cost | `强邻近证据` |
| advance/filter + visited mask | Gunrock | product-state frontier | all-pairs source 维、结果物化 | `强邻近证据` |
| masked SpMSpV、push/pull | GraphBLAST | Boolean semiring 上 graph-label matrix × state frontier | 一般 NFA 与多 label layout | `强邻近证据` |
| GPU WCOJ/intersection | cuMatch/AMHJ | CRPQ shared-variable join | RPQ atom 内 closure 仍须另一执行器 | `强邻近证据` |
| chunk allocation + double-buffer drain | INFINEL | endpoint/binding 流式输出 | RPQ-specific dedup/order | `强邻近证据` |
| SSD partition scheduling | GFlux | out-of-core label slices/product traversal | 正则语义、visited 与全局 dedup | `强邻近证据` |
| active SubCSR / hybrid transfer | Subway/Scaph/HyTGraph | 只传当前 `(label,q)` 可用邻接；随 frontier density 选 copy/zero-copy | state-aware consistency proof | `弱邻近证据` |
| CUDA-aware all-to-all | MNMGDatalog | owner-based distributed delta；join-key repartition | communication-aware automaton/source partition | `强邻近证据` |

Multi-GPU RPQ 不应只按 edge count 或 vertex count 分图。通信对象是 `(source,v,q)` delta，热点由 query label、automaton SCC、source batch 与 graph cut 共同决定。可选三种分解：复制图、分 sources（内存高、通信少）；分 graph、广播/路由 states（图不复制、每轮通信高）；二维 source×graph 分解（复杂但可平衡）。CRPQ 还要按 join variable 重分区 endpoint relations。MNMGDatalog 是强骨架，但 multi-GPU direction-optimized BFS 已证明低 compute/communication ratio 可让更多 GPU 适得其反。因此 scaling 必须同时报告 speedup、efficiency、NVLink/PCIe/network bytes、barrier time、load imbalance 和 replication factor。

动态图与 persistent RPQ 的 CPU 文献说明 delta 增量维护可行；GPU 难点是 edge update 与 visited/provenance invalidation。插入-only 可利用 monotone delta，删除需要 support counts/provenance 或重算。把 static cuRPQ 直接称为可扩展到动态图没有证据。

## 9. Machine Learning for RPQ/CRPQ

### 9.1 证据结论

截至检索日，没有发现经原文核验的 learned cardinality/selectivity、learned cost model 或 learned plan selector 直接面向完整 RPQ/CRPQ（尤其 Kleene closure）并证明端到端收益的工作。`[证据不足：目前只有传统 RPQ cost/sampling planner 与 BGP/subgraph learned methods，尚不能确认 learning-based RPQ optimization 已形成独立研究路线]`。

直接 RPQ 强基线反而是非学习方法：Waveguide/WavePlan 显示不同 automata/algebra plans 可相差 orders of magnitude；Nguyen 以 unit-subquery 建 cost model；Pang 2024 用 Monte Carlo cardinality 与 AODC/materialized views，在 Wikidata logs 上相对 ad-hoc 报总处理时间 9.73×，并说明 exact pair-label synopsis 构建超过 2 h [6,8,34]。这些是 learned 方法必须击败的对象。

### 9.2 生命周期 Evidence Matrix

| 层次 | 直接/邻近工作 | 输入→输出/标签/目标 | 是否改善真实执行 | 对 RPQ/CRPQ 的缺口 | 判断 |
|---|---|---|---|---|---|
| Query interface | Text2Cypher、CypherBench、Auto-Cypher [47–49] | schema+NL→Cypher；标签为 gold query/result | 主要是 syntax/EX，不是速度 | 需 property-path grammar、语义/资源 guard | 图接口有`直接证据`，优化仅`弱邻近` |
| Logical rewrite | LLM-R²、R-Bot、LITHE（SQL）[53–55] | query+rules+DB feedback→等价 rewrite；标签为 runtime/preference | 有 SQL e2e 证据 | RPQ equivalence、path mode、closure 与 engine hints | `强邻近证据` |
| Cardinality | LMKG、GNCE [31,32] | BGP/graph embeddings→cardinality；监督真值 | 多数只报 q-error/estimator latency | 不含 regex automaton、closure depth、cycles、GPU memory peak | `强邻近证据`；非 RPQ |
| RPQ cost/CE | Waveguide、Nguyen、Pang [6,8,34] | label stats/samples/query plan→cost/cardinality | 是，但非学习 | 可作为 residual-learning base | `直接证据（非学习）` |
| Algorithm/plan selection | SUBLIME；Bao/Lero [33,35,36] | query/data/plan features→algorithm/ranking；标签为 measured runtime | subgraph/SQL 有 e2e | 需 RPQ portfolio、GPU censoring/OOM labels | `强邻近证据` |
| Scheduling | Decima/WiSeDB [37,38] | DAG+resources/workload→schedule | 长作业有收益 | 短 RPQ 的 inference overhead、state-dependent DAG | `强邻近证据` |
| Hardware/engine routing | learned/zero-shot cost [39] | plan+data+hardware→runtime/engine | 非图为主 | CPU/GPU transfer、frontier/memory dynamics | `强邻近证据` |
| Partition/view | WISE/WawPart/MMC（传统）[40–42] | workload+graph→fragments/views | 图 workload 有收益 | learned policy 与重分区摊销尚缺 | `直接非学习 baseline` |
| Feedback/diagnosis | D-Bot、DBA-Bench [57,58] | logs/metrics/tools→diagnosis/action | diagnosis 正面；safe recovery 偏负面 | graph/GPU metrics、只读与 rollback | DB 直接、图`强邻近` |

### 9.3 最值得学习的目标不是 q-error，而是 decision regret

RPQ 特征至少应包括：regex operator counts、NFA states/transitions/SCC、ε-closure、bound endpoints、label frequency/joint transition statistics、graph degree/diameter proxy、sampled frontier growth、expected endpoint density、source batch、GPU VRAM/bandwidth/PCIe、resident indexes。输出可为 cardinality interval、peak-memory quantile、runtime distribution，或候选 plan ranking。标签来自真实执行的 time/peak VRAM/output/intermediate size/OOM/timeout；目标应最小化 workload runtime、tail latency、energy 或 plan regret，而非只最小化 q-error。

规则方法可能在 label independence、cycles、label correlation、alternation/star 组合、hardware contention 下失准；但这只证明“可能需要更强模型”，不证明需要 deep learning。合理的模型梯度是：解析式→线性/树模型→GBDT/ranker→小型 GNN；只有 query/data graph 表示确实带来跨模板收益时再上 GNN。LLM 不适合这一数值预测热路径。

训练数据可由 benchmark generator × graph snapshots × plan portfolio 离线执行产生；timeout/OOM 是 censored labels，不能丢弃。应做按 regex template、graph、scale、time、hardware 的 group split，避免随机 split 泄漏。报告采集 GPU-hours、训练时间、推理 p50/p95、更新频率和 break-even 次数。

## 10. LLM for Graph Databases 及其能力边界

### 10.1 已经可信：接口与辅助；尚不可信：直接内核控制

Text2Cypher 汇集 44,387 个 NL–Cypher pairs；Auto-Cypher 用 LLM-supervised generation/verification；Mind the Query 提供 27,529 对 NL–Cypher 与 11 个可执行 Neo4j graphs [47,49,50]。CypherBench 覆盖 11 个 property graphs、7.8M entities 和 10K+ questions；其最醒目的反例是 Claude 3.5 Sonnet `Exec.=96.34%` 但 result execution accuracy 仅 `61.58%`，GPT-4o 为 `94.93%/60.18%` [48]。所以“可执行”既不等于“语义正确”，更不等于“执行更快”。NL-to-SPARQL 工作同样主要解决 ontology/schema grounding 与 result correctness，而非 physical planning。

SQL 邻近证据更进了一步：LLM-QO 用 8B 模型生成 PostgreSQL plans并测真实执行，但需 A100/H100、batch 才能摊薄 generation latency [52]；LLM-R²、R-Bot、LITHE 把 LLM 限制在 rules/validator/cost filter 内，说明可靠结构是“LLM 生成候选，确定性系统裁决”[53–55]；GPTuner 让 GPT 离线阅读 manuals，再由 Bayesian Optimization 在线实测，避免把 LLM 放在每条 query 的热路径 [56]。这些都是 `强邻近证据`，不是 graph/RPQ 直接结果。

### 10.2 五层能力边界

- **接口层**：适合做 NL intent、schema linking、Cypher/GQL/SPARQL draft、解释与纠错；必须 grammar-constrained compile、schema/type check、read-only policy、sandbox execution 和 result oracle。
- **逻辑层**：可提出 reverse、factorization、common-subexpression/view、atom ordering 候选；只允许从已证明等价的 rewrite library/typed AST 中选择。自由改 regex 可能改变 zero-length、direction、walk/simple semantics。
- **代价层**：LLM 可离线抽取文档知识或给 feature hypotheses；不适合替代数值 CE/runtime model。自回归 latency、数值不稳定和版本漂移使其通常劣于 GBDT/解析式。
- **物理层**：不应直接逐 frontier 控制 CUDA block/grid、allocator 或 spill。更合理的是 LLM 调用确定性 optimizer；optimizer 用 telemetry 和轻量模型作实时决策。
- **运维层**：适合总结 Nsight/engine logs、生成诊断 checklist、调用只读工具；自动 remediation 必须 shadow test、白名单、post-condition 与 rollback。DBA-Bench 在 106 个 live PostgreSQL scenarios 上 best automated Safe Pass 仅 17.9%，human DBA 93.4%，是强烈反证 [58]。

### 10.3 延迟与收益的统一账本

对 workload `W`，至少报告：

`C(W)=T_collect+T_train+Σ(T_model+T_plan+T_exec)+λ_wrong·N_wrong+λ_unsafe·N_unsafe+T_maintenance`。

若 `N*=(T_collect+T_train+T_maintenance)/E[T_baseline−T_learned,e2e]` 的分母在置信区间内不显著为正，就没有 amortized 净收益。LLM 还要计 tokens/API fee 或本地 serving GPU/VRAM/batching wait、模型版本与五次重复方差。对于毫秒到秒级 GPU RPQ，传统 cost model 或 GBDT 几乎总是更实际；只有 query 很重、决策可缓存、LLM 离线运行或处理人类语义时，LLM 成本才可能被摊销。

## 11. GPU、ML 与 LLM 的交叉机会

最可信的组合是一个分层控制面，而不是端到端大模型：

`NL/日志 → LLM 候选与解释 → typed/semantic validator → 传统 + learned cost/memory model → 确定性 plan enumerator → CPU/GPU executor → telemetry feedback`。

其中 GPU 提供高吞吐、同时制造动态 frontier/VRAM/spill 难题；轻量 ML 学习难以手写的性能边界；LLM 处理人类语言、规则检索和低频 orchestration。可研究的交叉点按证据排序为：

1. `强邻近→研究设想`：用 GBDT/ranker 选 CPU/GPU、BFS/HL-DFS、WavePlan、source batch、segment/UR buffer；SUBLIME 与 learned plan ranking 说明 portfolio selection 可行，但 RPQ 数据尚需构建。
2. `研究设想`：cardinality + peak-memory joint prediction，输出 quantiles/OOM probability，用于 batch/spill/materialization；比只预测 cardinality 更贴近 GPU。
3. `研究设想`：CRPQ atom order、direction、early-binding traversal 与 WCOJ variable order 联合优化；以 Pang hypergraph plan space为合法候选集合。
4. `研究设想`：multi-GPU source/graph 二维 partition 与 online load balancing；标签是 execution/communication trace，目标含 p95 imbalance 与 bytes，不只 runtime。
5. `弱邻近→研究设想`：LLM 把用户意图编译为 typed RPQ/CRPQ，或读取 profiling report 后调用确定性 tuner；不让它直接写 CUDA launch policy。

一个负面但可能有价值的论文问题是：在足够强的规则/采样/GBDT baseline 下，LLM 是否始终不能覆盖其在线成本。只要实验设计完整，得出“不需要 LLM”同样是可靠贡献。

## 12. DFI-RPQ 与 cuRPQ 专题比较

| DFI-RPQ / GraphX | cuRPQ / GPU | 关系判定 | GPU 重设计与智能化机会 |
|---|---|---|---|
| vertex 内传播 automaton states | `(source,v,q)` implicit product traversal | 可迁移核心思想 | source identity 与标准 endpoint semantics 必须补回 |
| `deltaStates` | frontier/TG/checkpoint/expansion | `直接可迁移`的 semi-naive 思想 | 设计 bitmap/tuple frontier，避免 Spark object state |
| Frontier control | TG queue、batch/workload scheduling | 概念一致、粒度不同 | 轻量 selector 选 batch/TG/static-hop；LLM 不合适 |
| 发送前状态筛选 | segmented visited set | `直接可迁移`但语义需修正 | 由“max depth”改为 reachability bit；需要 source/state 维 |
| label dictionary/index | LGF label/direction slices | `直接可迁移` | CSR/CSC per-label、resident/spill policy；可学 layout/view choice |
| Spark shuffle | H2D/D2H、PCIe/NVLink/MPI | 仅概念类比 | GPU 内 atomic/dedup 与跨设备 transfer 必须分别计量 |
| distributed heap/shuffle pressure | VRAM segment/result pressure + host/SSD | 目标相似、机制不同 | memory quantile、batch sizing、spill policy 是优先 ML 点 |
| BSP/Pregel supersteps | kernels、TG hop boundaries、stream events | 同步层次不同 | kernel fusion/persistent kernels；不能机械一 superstep 一 kernel |
| DFI “保留更深 depth”策略 | HL-DFS 先短后深、hop-limited expansions | 名称近似但机制/正确性不同 | DFI depth policy 应废弃或仅用于显式 bounded semantics |
| 单 RPQ、所有顶点初态 | single/source-batch/all-pairs RPQ；多 atoms CRPQ | 输出语义不一致 | 先建立 single-source 与 `(s,t)` oracle，再做 CRPQ |
| 接受顶点/统计返回 | endpoint-pair UR→CPU LGF materialization | 必须重写 | streaming output、dedup、D2H、count-only 与 full materialization 分开测 |
| EdgePartition2D 分布扩展 | sources/TGs 多 GPU 分发 | 仅概念类比 | 要按 `(label,q)` 活跃流与 join keys，而非静态 edge count |
| GraphX local-mode 实验 | A100 + CPU/SSD heterogeneous | 不可直接性能比较 | 统一语义、数据、输出与 end-to-end 计时后才比较 |

可直接继承的是 automaton compile、ε-closure、integer label table、delta/frontier 与“只有新状态继续传播”的直觉。只能类比的是 Spark partition/shuffle/BSP 与 GPU segment/kernel/stream。需要重做的是 source identity、visited semantics、layout、allocator、materialization、multi-GPU communication 和 correctness oracle。

ML 最合适插在 traversal/plan/batch/spill/atom order 的**候选选择**，其输入是结构与运行特征；LLM 最多做 query formulation、debugging、报告解释。visited bit test、dedup、kernel mapping 等纳秒/微秒级确定性内核不适合 LLM。

## 13. 实验方法、公平比较与可复现性

### 13.1 首先冻结语义与 oracle

为每条 query 声明 source/target bindings、walk/trail/simple/shortest、zero-length、set/bag、endpoint/path/count、length constraint、inverse edge。以小图 CPU exhaustive product-graph evaluator 作 oracle；随机生成小图与 regex 做 differential/property-based testing；CRPQ 再用 relational homomorphism oracle。任何 hop cap、近似、漏答阈值必须单列，不能混入 exact baseline。

### 13.2 Benchmark 矩阵

- 图：LDBC SNB 多 scale、Wikidata/DBpedia 类多 label、LiveJournal/Patents 仅作结构压力、低/高直径 synthetic、低/高 label entropy、skew/hubs；公开转换脚本与 hashes。
- RPQ：concat/union/star/plus/inverse/ε，rare/common labels，small/large NFA，single-source/1–4096 sources/all-pairs，稀疏到近二次输出。
- CRPQ：chain/star/cycle/shared endpoints，selective/nonselective atoms，最终小但中间大的 adversarial cases。
- 硬件：CPU cores/RAM/NUMA；GPU 型号/SM/VRAM/power cap；PCIe/NVLink；SSD；软件/driver/compiler/commit。至少一张消费级 16–24GB 与一张 80GB（若可获得）；multi-GPU 另报拓扑。

### 13.3 时间与资源账本

分别报告 parse/load、label index/LGF build、automaton compile、plan/model inference、H2D、kernel、allocation/dedup、D2H、CPU materialization、join、spill/I/O 和 total cold/warm/amortized。主结果必须 full endpoint materialization；count-only 可作另一个 mode，不能混比。记录 peak VRAM、host RSS、disk bytes、PCIe/NVLink/network bytes、GPU utilization/energy、intermediate/output rows。

每个配置 warm-up 后至少多次独立运行，报告 median、IQR/CI、p95；固定 timeout（如 1 h）与 OOM 定义，保留失败样本，用 capped workload time 并做 sensitivity。最大 speedup 旁必须给 geometric mean、total workload time 与 regression count。preprocessing/view/index build 给 amortization break-even。

### 13.4 Baselines

CPU：correct product-BFS、Ring-RPQ/Waveguide 或可用 graph DB、DuckDB/Umbra algebra、DFI 修正语义版。GPU：cuRPQ（若 artifact 获得）、GPUJoin/GPUlog 或 GraphBLAST prototype、BFS/HL-DFS/level-wise ablations、UM/out-of-core variants。CRPQ：binary join、WCOJ/cuMatch、Pang 2026 plan enumeration。ML：规则、analytic/sampling cost、single-best、random、GBDT、oracle portfolio；LLM：无 LLM、retrieval/rule、小模型、大模型加 validator。

公开 code、containers、raw per-query logs、失败输出、训练 splits/seeds/model weights。closed LLM 记录精确 model snapshot、prompt、temperature、five-run variance 与 token cost。没有这些信息的“最高 X 倍”只能视为案例，不是一般性结论。

## 14. 争议、负面结果和证据不足之处

1. **“首个 GPU RPQ”**：检索支持 cuRPQ 的限定声明，但语料只出现一个直接系统，无法用一个作者群体完成独立复现；且早有 FPGA/PIM RPQ。
2. **性能峰值的解释**：4,945× 等数字真实出现在作者实验，但不是平均值；部分 baseline timeout/OOM/W.A.，single-source 反而可能输给 DuckDB，不能概括成所有 RPQ。
3. **multi-GPU**：Fig.18(b) 有 2.4–2.9×，硬件节却只写一张 A100；型号、互连、I/O、聚合未说明。`[未确认：三 GPU 完整实验配置无法从作者版恢复]`。
4. **CRPQ breadth**：五个由 LSQB patterns 改造的 queries 证明可运行，不证明全部 CRPQ shapes/semantics；逐 atom 物化也未与 2026 联合 CRPQ planner 比较。
5. **OOM 的含义**：cuRPQ 借 CPU/SSD 与 chunked materialization 避免测试内 OOM，不是无界输出保证。输出本身可近二次，系统只能 spill/stream/拒绝。
6. **GPU utilization**：cuRPQ L2 hit 高且 DRAM throughput低，作者判断 compute-dominant；这与一般“图遍历一定 memory-bound”不同，提示 automaton/control/visited overhead 可能主导，需独立 profiler 验证。
7. **learned RPQ 空白**：未发现直接工作既是机会也是风险：可能因为可解释 sampling/规则已经足够，或公开 workload 不够训练，而非遗漏一个显然可学的问题。
8. **q-error 陷阱**：learned CE 的 q-error 改善不保证 plan/runtime 改善；必须报告 plan regret 与实际执行。
9. **SPARQL RL 反例**：初步实验中 RL planning 0.02–1.0s，而传统 planning 多为 0.001–0.017s，execution saving 可被规划开销吞没 [43]。
10. **LLM correctness**：高 executable rate 与约六成 result accuracy 可同时出现；自由 rewrite 可能静默改变 RPQ 语义。
11. **Agent safety**：DBA-Bench 的低 Safe Pass 表明 agentic database management 还不能无监督接管生产，更不能据诊断文本声称性能闭环。
12. **DFI-RPQ 基线**：当前深度/输出/计时问题使其不能直接作为标准 all-pairs RPQ 性能 baseline；先修语义比 CUDA port 更优先。

## 15. 候选研究方向矩阵

### A. 入门和复现（低风险）

| 方向与具体 RQ | 缺口、MVP、数据与 baseline | ML/LLM、硬件、验证 | 里程碑与风险/定位 |
|---|---|---|---|
| **A1 语义正确的 CPU–GraphX–CUDA RPQ microbenchmark**：相同 endpoint-pair semantics 下各阶段成本怎样？ | 先修 DFI source/visited/timing；CPU product-BFS oracle；CUDA label-CSR frontier；LDBC/LiveJournal/synthetic；对 Naive/Delta/Frontier/Ring-like CPU | 不需要 ML/LLM；1×消费 GPU 即可；测 correctness、cold/warm、H2D、kernel、D2H/materialization | 3月：oracle+single-source；6月：all-pairs batch+报告；1年：公开 suite/CRPQ hooks。风险：cuRPQ artifact 缺失；定位：复现/课程项目，可成为论文基础设施 |
| **A2 BFS–DFS–HL-DFS 可解释性能模型**：哪些结构触发策略切换？ | 同一 CUDA kernel family；特征为 frontier growth、degree/label skew、NFA SCC；baseline 固定 BFS/DFS/HL-DFS、手写 threshold、oracle | 先用线性树/GBDT，不需 LLM；单 GPU；正确性固定后比 time/VRAM/divergence | 3月：trace collector；6月：规则模型；1年：跨图 selector。风险：策略性能差距不足；定位：课程→硕士预研 |
| **A3 cuRPQ-style segment/BIM 独立复现**：bounded VRAM 下 visited 与输出如何权衡？ | MVP 只支持 `a*`/小 DFA、source batching、segment bitmap、双 result buffer；baseline dense bitmap、UM、no-overlap；输出密度 sweep | 不需要 ML；24GB GPU 足够，SSD 可选；验证 result hash、peak VRAM、overlap | 3月：segment pool；6月：BIM；1年：一般 NFA+artifact。风险：工程量与原作细节不足；定位：复现论文/系统基础 |

### B. 适合硕士论文（中等风险，按推荐顺序）

**B1 Learned traversal/WavePlan portfolio selection（首选）。** RQ：能否依据 graph、regex、source batch 与 hardware features，在 CPU/GPU、BFS/HL-DFS、forward/reverse、base/start-in-middle plans 中选择，使 e2e runtime/VRAM 优于规则？直接 learned RPQ 证据为空；WavePlan/cuRPQ 提供候选，SUBLIME 提供强邻近方法。规则可能败在 label correlation、cycles、frontier phase changes；但优先用 GBDT/ranker，不需要 LLM。输入为 NFA/label/frontier/hardware features，输出 plan rank；标签为 censored runtime、OOM、peak VRAM；目标为 regret/total time。训练以生成 queries 与公开图离线 racing 获得，单 A100/4090级即可。MVP 只选 3 策略；baseline 为 single-best、rare-label rules、analytic cost、random、oracle。以 exact output、held-out template/graph/scale/hardware、e2e time 验证。它把 DFI frontier 与 cuRPQ TG/WavePlan 联接。3月做执行器+trace，6月完成 GBDT 与强 baseline，1年扩展 CRPQ/跨硬件。最大风险是 oracle gap 小或训练采集过贵；适合硕士论文。

**B2 RPQ cardinality + peak-memory residual model（推荐）。** RQ：在 Pang/Nguyen/Waveguide 基础上学习 residual/uncertainty，能否同时降低 plan regret 与 OOM？现有 BGP CE 不能处理 closure，直接交叉证据为空。规则不足源于 cycle/label correlation；模型输入为 automaton、sampled frontier curve、label-pair stats、bindings/hardware，输出 cardinality interval、peak VRAM quantile/OOM probability；标签来自 exact count/telemetry，目标为 quantile loss + downstream regret。无需 LLM；单 GPU只用于采集。MVP 先 single RPQ、2–3 graph scales；baseline 为 independence、sampling/Pang/Nguyen、pure GBDT、oracle。验证 q-error只作次要指标，主看 selected-plan runtime、spill/false-OOM。DFI logs 可改造成第一版 trace schema，cuRPQ segment pressure 是目标。3月建 workload/oracle，6月做 residual，1年接 optimizer。风险是 sampling 已足够强；适合硕士论文且负结果可发表为 benchmark。

**B3 GPU memory-aware batching/spill/materialization。** RQ：能否在线选择 source batch、segment/UR buffers、CPU spill 与 materialization mode，减少 OOM 和 tail latency？直接证据只有 cuRPQ 手工配置/消融，INFINEL/HyTGraph 是邻近。规则难覆盖输出密度突变；模型输入 sampled frontier、segment occupancy、drain bandwidth，输出 batch resize/spill action，标签为 time/peak/OOM；先做 contextual bandit/GBDT，不用 LLM。训练可在线从 safe actions 收集；一张 24GB GPU + 主存/SSD。baseline 为 fixed 24GB proportions、geometric backoff、UM、oracle replay。正确性以 chunk hash/dedup，性能以 completed-query coverage、p95、bytes、energy。3月做 telemetry/replay simulator，6月 supervised policy，1年 safe online adaptation。最大风险是策略收益被 I/O 主导；适合系统型硕士论文。

**B4 CRPQ atom exploration–join 联合优化。** RQ：何时完全物化 atom，何时从已有 bindings 启动/反向遍历或 early semijoin？Pang 2026 是 CPU 直接 planner，cuRPQ 是 GPU 执行直接证据，但二者尚未结合。输入 query hypergraph、atom automata、CE/memory，输出 atom order、direction、materialize/pipeline、WCOJ variable order；标签为 runtime/intermediate/VRAM，可先 cost-based search，ML 只做 ranking/pruning，不需要 LLM。MVP 限 chain/star/cycle、2–4 atoms；baseline cuRPQ-style full materialize+WCOJ、binary join、Pang-style plan、oracle。需 A100级更方便但 24GB可用小 scale。用 exhaustive small-plan oracle、exact results、plan regret 验证。3月做 CRPQ oracle，6月实现两种 interleave operator，1年 learned ranker。风险是工程与搜索空间过大；硕士论文中高风险。

**B5 Adaptive CPU–GPU operator selection。** RQ：single-source/小 frontier 是否留 CPU，而高并行 atom 上 GPU，并把 CPU materialization 与 GPU exploration动态配平？cuRPQ 明确 single-source GPU 反例与 BIM CPU bottleneck，证据扎实。输入 batch/frontier/output rate、CPU/GPU queue、PCIe，输出 operator/place/batch；标签为 stage latency，目标 throughput/p95。规则/queueing model 是强 baseline，小型 online regression 足够，无需 LLM。MVP 为 CPU BFS + GPU BFS + asynchronous materializer；硬件一 CPU+GPU。3月统一 operator API，6月 threshold/model，1年 CRPQ pipeline。风险是跨设备转换成本抵消收益；适合硕士论文。

multi-GPU partition 可作为 B4/B5 后续而非首个课题：没有至少两张相同 GPU 与可控互连时，很难做可信结论。若硬件具备，可将 RQ 定为 source replication、graph partition、二维分解何时最优；baseline hash/METIS、source-only、MNMGDatalog式 owner all-to-all；目标同时包含 runtime、bytes、replication、imbalance。

### C. 高风险探索

**C1 LLM agent + deterministic RPQ optimizer。** LLM 只把 NL/日志转为 typed intent、候选 rewrite 或调优任务，validator 冻结语义，cost/memory model 与实测执行裁决。训练可用 Text2Cypher/Mind the Query 加自动生成 RPQ queries；baseline rule/template、RAG小模型、LLM without guard、human checklist。指标同时含 result EX、unsafe rate、LLM+DB total latency、token cost、repeatability、performance regret。3月做 read-only query assistant，6月加 plan explanation/sandbox，1年才考虑闭环建议。最大风险是语言层贡献与 GPU 内核脱节、无法证明净性能收益；适合高风险长期方向，不建议作为唯一硕士主线。

**C2 Multi-GPU learned end-to-end execution policy。** 状态含 per-GPU frontier/segment/links，动作含 source/partition migration、batch与spill，reward 为完成时间−通信−OOM penalty。至少需 4 GPU/NVLink或集群；标签/交互昂贵，模拟器偏差大；baseline source batching、METIS、greedy work stealing、analytic queueing。3月只能 trace/replay，6月做 simulator/offline RL，1年才有真实多 GPU；失败风险最高，适合博士/团队项目，不建议资源有限的硕士生首选。

## 16. 分阶段学习与复现路线

### 阶段 1：RPQ/CRPQ 必要基础（4–6 周）

概念：endpoint/walk semantics、2RPQ、NFA/product graph、CRPQ homomorphism、automata vs algebra、WavePlan、cardinality/materialization。阅读顺序：Cruz [2] 的递归图查询动机；Mendelzon–Wood [3] 的 simple-path复杂性边界；Angles survey [4] 的 RPQ/CRPQ与语义章节；Barceló [5] 相应 survey 部分；Waveguide/WavePlan [6] 的 plan representation与实验；Ring-RPQ [7] 的索引/遍历；Pang MVS [8] §3–7；Pang CRPQ [9] 的 hypergraph/operators。小任务：实现 ε-NFA + CPU product-BFS，输出 `(s,t)`；小图 exhaustive oracle；实现两个方向和一个 CRPQ join。过关标准：能解释 RPQ≠BFS、CRPQ≠普通 CQ、endpoint≠paths，并通过随机 differential tests。

### 阶段 2：CUDA 与 GPU 图计算（6–8 周）

概念：warp/occupancy、coalescing、atomics、shared/global memory、streams/events、scan/sort/bitmap、CSR/CSC、frontier push/pull、load balance、CUDA profiling、UM/pinned memory。材料：CUDA C++ Programming Guide（Programming Model、Memory Hierarchy、Execution Configuration、Streams）；NVIDIA Best Practices Guide（coalescing、occupancy、transfer）；Merrill et al. scalable GPU graph traversal；Gunrock [30] 的 abstraction/load balancing/evaluation；Enterprise direction BFS；GraphBLAST [22] masked/push-pull；GPUJoin [18] iterative RA；Subway [27] out-of-core。小任务：CSR BFS、bitmap visited、edge/warp mapping、push/pull切换，Nsight记录 divergence/throughput；再把 state id 加入 work item。过关标准：同一输入 exact matching CPU；能解释瓶颈而非只报 kernel time；会测 H2D/D2H与peak VRAM。

### 阶段 3：GPU 数据库与 cuRPQ（6–10 周）

概念：semi-naive fixed point、GPU join/dedup、WCOJ、source batching、HL-DFS/TG、segment pool、LGF/BIM、out-of-core、multi-GPU communication。精读：cuRPQ [1] 全文，重点 §2、§4–8/Table 3–8/Fig.12–18；WavePlan [6] 对照；GPUJoin [18]；GPUlog [19]；MNMGDatalog [21]；cuMatch [23]；INFINEL [25]；GFlux [26]。小任务：实现 2–3 个策略、source batching、分段 visited与双缓冲 materialization；复做一个 cuRPQ 消融而非追求最大 speedup。过关标准：能完整列出一次 query 的时间/内存账本；能解释 4,945× 的确切条件、single-source反例、3-GPU证据缺口；生成可复现实验脚本。

### 阶段 4：Learned Query Optimization 与 LLM for Databases（8–12 周，完成前三阶段后）

概念：CE/q-error vs plan regret、cost/ranking/portfolio、censored runtime、OOD splits、online feedback、安全与语义验证、amortized cost。阅读：LMKG [31] 实验/训练成本；GNCE [32] query encoder/evaluation；SUBLIME [33] feature/portfolio/oracle gap；Bao [35] candidate/hints；Lero [36] ranking/generalization；simple adaptive vs learned [44] 负面比较；CypherBench [48] Exec/EX；GPTuner [56] “LLM offline + BO online”；D-Bot/DBA-Bench [57,58] safety boundary。小任务：从阶段3 traces训练 decision tree/GBDT 选两种 traversal，按 query-template holdout；再做一个只读 LLM query assistant并计 total latency。过关标准：强规则 baseline、oracle selector、OOD split、training/inference cost齐全；能明确说何时“不需要 ML/LLM”。

## 17. 对 RQ1、RQ2、RQ3 的逐项回答

**RQ1。** Automata-based RPQ 最有效的 GPU 映射是隐式 product traversal：把 sources、vertices、automaton states 组织成批量 TG/frontier，按 label-aware CSR/CSC扩展，用 bitmap/segmented visited去重。single-source 并行度不足，all-pairs/source batch 才能发挥 GPU；但 source 维又使 visited/output 接近二次。HL-DFS 在局部性、短路优先和可调并行间折中；push/pull/hybrid是否合适取决于 active product edges而非普通 vertex frontier。CRPQ 需把 atom direction/materialization与 WCOJ variable order共同规划。显存、结果物化、CPU drain、PCIe/SSD 和负载偏斜与 kernel 同等重要。multi-GPU direct evidence 只有 cuRPQ 的有限单机 batch scaling；distributed/dynamic GPU RPQ 尚未成熟。GPU recursive RA、WCOJ、INFINEL、GFlux、MNMGDatalog 是清楚的可迁移组件，不能当作完整 RPQ 先例。

**RQ2。** 接口层已有丰富 Text-to-Cypher/SPARQL 直接证据，但它证明的是生成/答案，不是优化。RPQ/CRPQ 的直接 learned CE/cost/plan evidence 在本次检索中为空；BGP CE、subgraph algorithm selection、SQL learned optimizer、scheduling与 tuning是强邻近。最合理的 ML 位置是 cardinality/memory/runtime prediction、portfolio/ranking、batch/spill和 CPU/GPU scheduling；用实测标签和强规则 fallback。LLM 更适合 NL query、受限 rewrite候选、文档/日志理解和上层 agent，不适合执行内核。对于高性能 GPU RPQ，解析式/采样/GBDT 的微秒–毫秒、确定性与本地部署通常胜过 LLM；LLM latency、随机性、语义错误和 serving成本很可能抵消收益，除非离线、可缓存或 query 极重。

**RQ3。** 最适合硕士生的是先建立正确 benchmark与 trace，再做轻量 traversal/plan selector、cardinality+memory residual或 memory-aware batching；它们都有明确 action space、可获得的执行标签、一张 GPU可完成，并能用 oracle/regret/e2e time证伪。CRPQ 联合 planning 与 CPU–GPU adaptive pipeline适合系统能力较强者。multi-GPU learned policy和 LLM autonomous optimizer因硬件、训练、正确性和归因困难属于高风险。推荐主线为 A1→A2→B1/B2，再视资源进入 B3/B4；LLM 作为副线或工具层，而非论文唯一性能主张。

## 18. 调研局限

检索以中英文关键词、正式页面、作者版/arXiv及 citation snowballing 为主，无法证明绝对不存在未索引、非英文、工业内部或尚未公开的 GPU RPQ 系统。cuRPQ 发表很新，forward citations 与独立复现时间不足；cuRPQ+、FICE、Text2GQL-Bench、DBA-Bench 等 2026 工作的成熟度低于多年复现的经典系统。部分邻近 GPU 论文只能从官方摘要/可访问作者版恢复实验，未确认之处没有用于关键数字。

本科论文的分析基于提交文档与当前 workspace code/known-issues，而非重新在原 Spark 环境复现实验；因此正确性问题是高优先级审计发现，不是已发表勘误。cuRPQ 的性能数字来自作者版，尚未在本机 A100 复现；缺少 artifact 与三 GPU配置限制了公平性结论。

ML/LLM 领域变化快，闭源模型版本和 benchmark contamination会改变绝对准确率。报告刻意将 relational SQL、BGP、subgraph matching降为邻近证据，这可能牺牲广度，但避免把“AI+graph”误写成 RPQ执行证据。最终候选方向是基于当前证据与硕士资源约束的研究设计，不是收益保证。

### 18.1 质量门禁结果

- GPU 是第 6–8、11–13、15 节的主线；GNN 只作为 KG cardinality estimator，未当作图数据库执行论文。
- Text-to-Cypher/SPARQL 与 query optimization 分栏；没有用 generation accuracy 支撑执行加速。
- 对 direct learned/LLM RPQ/CRPQ 的结论是“未检得”，不是虚构趋势；相邻证据均标级。
- cuRPQ 新颖性经过异名、FPGA/PIM、GraphBLAS、TC/Datalog 与前后向引用反证；性能数字绑定了 query、scale、baseline、硬件与失败状态。
- 预处理、transfer、materialization、training/inference 与 LLM cost 已进入实验账本；ML 候选均设置解析式、采样、规则、single-best 与 oracle baseline。
- 三个 RQ 已逐项回答；方向按资源和失败风险分层，推荐从语义 oracle/benchmark 开始，而非同时学习所有分支。

## 19. 经核验的参考文献

[1] Sungwoo Park, Seohyeon Kim, Min-Soo Kim, “cuRPQ: A High-Performance GPU-Based Framework for Processing Regular and Conjunctive Regular Path Queries,” *Proceedings of the ACM on Management of Data*, 4(3), SIGMOD 2026, DOI: 10.1145/3802033; arXiv:2602.20748. 状态：SIGMOD 2026 accepted author version。核心证据位置：§2 definitions；§4–7 methods；§8.1 setup；Fig.12–18/Table 3–8 results and ablations。

[2] Isabel F. Cruz, Alberto O. Mendelzon, Peter T. Wood, “A Graphical Query Language Supporting Recursion,” *ACM SIGMOD Record*, 16(3), 1987, pp. 323–330. DOI: 10.1145/38713.38749.

[3] Alberto O. Mendelzon, Peter T. Wood, “Finding Regular Simple Paths in Graph Databases,” *SIAM Journal on Computing*, 24(6), 1995, pp. 1235–1258. DOI: 10.1137/S009753979122370X.

[4] Renzo Angles, Marcelo Arenas, Pablo Barceló, et al., “Foundations of Modern Query Languages for Graph Databases,” *ACM Computing Surveys*, 50(5), 2017, Article 68. DOI: 10.1145/3104031; arXiv:1610.06264.

[5] Pablo Barceló, “Querying Graph Databases,” *PODS 2013*, pp. 175–188. DOI: 10.1145/2463664.2465216.

[6] Nikolay Yakovets, Parke Godfrey, Jarek Gryz, “Query Planning for Evaluating SPARQL Property Paths,” *SIGMOD 2016*, pp. 1875–1889. DOI: [10.1145/2882903.2882944](https://doi.org/10.1145/2882903.2882944). 核心证据位置：WavePlan definition、cost-based plan alternatives 与 evaluation sections。

[7] Diego Arroyuelo, Adrián Gómez-Brandón, Aidan Hogan, et al., “Optimizing RPQs over a Compact Graph Representation,” *The VLDB Journal*, 33(2), 2024, pp. 349–374. DOI: [10.1007/s00778-023-00811-2](https://doi.org/10.1007/s00778-023-00811-2).

[8] Yue Pang, Lei Zou, Jeffrey Xu Yu, Linglin Yang, “Materialized View Selection & View-Based Query Planning for Regular Path Queries,” *Proceedings of the ACM on Management of Data*, 2(3), 2024, Article 152. DOI: [10.1145/3654955](https://doi.org/10.1145/3654955).

[9] Yue Pang, Lei Zou, Angela Bonifati, M. Tamer Özsu, Xiaofang Zhou, “A Unified Query Planning Framework for Conjunctive Regular Path Queries,” *Proceedings of the VLDB Endowment*, 19(10), 2026, pp. 2686–2698. DOI: 10.14778/3828612.3828624. 状态：VLDB 2026 正式论文。

[10] Mahmoud Abo Khamis, Ahmet Kara, Dan Olteanu, Dan Suciu, “Output-Sensitive Evaluation of Regular Path Queries,” *Proceedings of the ACM on Management of Data*, 3(2), 2025. DOI: 10.1145/3725322.

[11] Anil Pacaci, Angela Bonifati, M. Tamer Özsu, “Regular Path Query Evaluation on Streaming Graphs,” *SIGMOD 2020*, pp. 1415–1430. DOI: 10.1145/3318464.3389733; arXiv:2004.02012.

[12] Georgiy Belyanin, Rodion Suvorov, Semyon Grigorev, “Single-Source Regular Path Querying in Terms of Linear Algebra,” *VLDB 2025 LSGDA Workshop*. [Official PDF](https://www.vldb.org/2025/Workshops/VLDB-Workshops-2025/LSGDA/LSGDA25_12.pdf); arXiv:[2412.10287](https://arxiv.org/abs/2412.10287); artifact: `SparseLinearAlgebra/la-rpq`. 状态：正式 workshop paper；GPGPU 明列 future work。

[13] Ruoyan Ma, Shengan Zheng, Guifeng Wang, et al., “Accelerating Regular Path Queries over Graph Database with Processing-in-Memory,” *DAC 2024*, 89:1–89:6. DOI: [10.1145/3649329.3656235](https://doi.org/10.1145/3649329.3656235); arXiv:[2403.10051](https://arxiv.org/abs/2403.10051).

[14] Weihan Kong, Shengan Zheng, Yifan Hua, et al., “PimBeam: Efficient Regular Path Queries Over Graph Database Using Processing-in-Memory,” *IEEE TPDS*, 36(5), 2025, 1042–1057. DOI: [10.1109/TPDS.2025.3547365](https://doi.org/10.1109/TPDS.2025.3547365).

[15] Xiangyang Gou, Xinyi Ye, Lei Zou, Jeffrey Xu Yu, “LM-SRPQ: Efficiently Answering Regular Path Query in Streaming Graphs,” *PVLDB*, 17(5), 2024, 1047–1059. DOI: [10.14778/3641204.3641214](https://doi.org/10.14778/3641204.3641214); [official PDF](https://www.vldb.org/pvldb/vol17/p1047-zou.pdf).

[16] Siyuan Zhang, Kai Zhang, Zhenying He, et al., “DRPQ: Distributed Evaluation of Regular Path Queries on Streaming Graphs,” *PACMMOD*, 3(6), Article 317, 2025 / SIGMOD 2026. DOI: [10.1145/3769782](https://doi.org/10.1145/3769782).

[17] Tomáš Faltín, Vasileios Trigonakis, Ayoub Berdai, et al., “Distributed Asynchronous Regular Path Queries (RPQs) on Graphs,” *Middleware 2023 Industry Track*, 35–41. DOI: [10.1145/3626562.3626833](https://doi.org/10.1145/3626562.3626833).

[18] Ahmedur Rahman Shovon, Thomas Gilray, Kristopher Micinski, Sidharth Kumar, “Towards Iterative Relational Algebra on the GPU,” *USENIX ATC 2023*, 1009–1016. [Official USENIX page](https://www.usenix.org/conference/atc23/presentation/shovon). 证据：A100、TC、pinned/UM、OOM 与代码链接。

[19] Yihao Sun, Ahmedur Rahman Shovon, Thomas Gilray, Sidharth Kumar, Kristopher K. Micinski, “Optimizing Datalog for the GPU,” *ASPLOS 2025*. [Author publication page](https://kmicinski.com/publications/). 状态：正式论文；本报告的数字来自作者版实验表。

[20] Yihao Sun, Sidharth Kumar, Thomas Gilray, Kristopher K. Micinski, “Column-Oriented Datalog on the GPU,” *AAAI*, 39(14), 2025, 15177–15185. DOI: [10.1609/aaai.v39i14.33665](https://doi.org/10.1609/aaai.v39i14.33665); arXiv:[2501.13051](https://arxiv.org/abs/2501.13051).

[21] Ahmedur Rahman Shovon, Yihao Sun, Kristopher K. Micinski, Thomas Gilray, Sidharth Kumar, “Multi-Node Multi-GPU Datalog,” *ICS 2025*, 822–836. DOI: [10.1145/3721145.3730431](https://doi.org/10.1145/3721145.3730431); [ALCF official page](https://www.alcf.anl.gov/publications/multi-node-multi-gpu-datalog).

[22] Carl Yang, Aydın Buluç, John D. Owens, “GraphBLAST: A High-Performance Linear Algebra-based Graph Framework on the GPU,” *ACM TOMS*, 48(1), Article 1, 2022. DOI: [10.1145/3466795](https://doi.org/10.1145/3466795).

[23] Sungwoo Park, Seyeon Oh, Min-Soo Kim, “cuMatch: A GPU-based Memory-Efficient Worst-case Optimal Join Processing Method for Subgraph Queries with Complex Patterns,” *PACMMOD*, 3(3), Article 143, 2025. DOI: [10.1145/3725398](https://doi.org/10.1145/3725398); artifact: [GitHub](https://github.com/hellogaon/cuMatch).

[24] Haicheng Wu, Daniel Zinn, Molham Aref, Sudhakar Yalamanchili, “Multipredicate Join Algorithms for Accelerating Relational Graph Processing on GPUs,” *ADMS 2014*. [Official ADMS proceedings](https://www.adms-conf.org/). `[未确认：论文 DOI 未分配/未从正式页面恢复]`。

[25] Sungwoo Park, Seyeon Oh, Min-Soo Kim, “INFINEL: An Efficient GPU-Based Processing Method for Unpredictable Large Output Graph Queries,” *PPoPP 2024*, 147–159. DOI: [10.1145/3627535.3638490](https://doi.org/10.1145/3627535.3638490); [artifact](https://github.com/hellogaon/INFINEL).

[26] Seyeon Oh, Heeyong Yoon, Donghyoung Han, Min-Soo Kim, “GFlux: A Fast GPU-Based Out-of-Memory Multi-Hop Query Processing Framework for Trillion-Edge Graphs,” *ICDE 2025*, 932–945. DOI: [10.1109/ICDE65448.2025.00075](https://doi.org/10.1109/ICDE65448.2025.00075).

[27] Amir Hossein Nodehi Sabet, Zhijia Zhao, Rajiv Gupta, “Subway: Minimizing Data Transfer during Out-of-GPU-Memory Graph Processing,” *EuroSys 2020*. DOI: [10.1145/3342195.3387537](https://doi.org/10.1145/3342195.3387537).

[28] Shuai Zheng, Changyou Zhang, et al., “Scaph: Scalable GPU-Accelerated Graph Processing with Value-Driven Differential Scheduling,” *USENIX ATC 2020*. [Official USENIX search page](https://www.usenix.org/conference/atc20). `[未确认：无 DOI；完整作者序列以会议 PDF 为准]`。

[29] Qiange Wang, Xin Ai, Yanfeng Zhang, Jing Chen, Ge Yu, “HyTGraph: GPU-Accelerated Graph Processing with Hybrid Transfer Management,” *ICDE 2023*. DOI: [10.1109/ICDE55515.2023.00128](https://doi.org/10.1109/ICDE55515.2023.00128).

[30] Yangzihao Wang, Yuechao Pan, Andrew Davidson, et al., “Gunrock: GPU Graph Analytics,” *ACM TOPC*, 4(1), Article 3, 2017. DOI: [10.1145/3108140](https://doi.org/10.1145/3108140).

[31] Antonia Davitkova, Damian Gjurovski, Sebastian Michel, “LMKG: Learned Models for Cardinality Estimation in Knowledge Graphs,” *EDBT 2022*. DOI: [10.48786/edbt.2022.07](https://doi.org/10.48786/edbt.2022.07).

[32] Thomas Schwabe, Maribel Acosta, “Cardinality Estimation over Knowledge Graphs with Embeddings and Graph Neural Networks,” *PACMMOD*, 2(1), 2024. DOI: [10.1145/3639299](https://doi.org/10.1145/3639299).

[33] Gökhan Kuraya, Kostas Skitsas, Davide Mottin, et al., “SUBLIME: Selecting Subgraph Matching Algorithms via Machine Learning,” *PACMMOD*, 4(3), Article 238, 2026. DOI: [10.1145/3802115](https://doi.org/10.1145/3802115). 状态：SIGMOD 2026；非 RPQ。

[34] Van-Quyet Nguyen, Quoc-Thinh Huynh, Kyu-Young Kim, “Estimating Searching Cost of Regular Path Queries on Large Graphs by Exploiting Unit-subqueries,” *Journal of Heuristics*, 28(2), 2022, 149–169. [Springer official title page](https://link.springer.com/journal/10732). `[未确认：DOI 未从当前可访问正文恢复]`。

[35] Ryan Marcus, Parimarjan Negi, Hongzi Mao, et al., “Bao: Making Learned Query Optimization Practical,” *SIGMOD 2021*. DOI: [10.1145/3448016.3452838](https://doi.org/10.1145/3448016.3452838).

[36] Rong Zhu, Wei Chen, Bolin Ding, et al., “Lero: A Learning-to-Rank Query Optimizer,” *PVLDB*, 16(6), 2023, 1466–1479. DOI: [10.14778/3583140.3583160](https://doi.org/10.14778/3583140.3583160).

[37] Hongzi Mao, Malte Schwarzkopf, Shaileshh Bojja Venkatakrishnan, et al., “Learning Scheduling Algorithms for Data Processing Clusters,” *SIGCOMM 2019*. DOI: [10.1145/3341302.3342080](https://doi.org/10.1145/3341302.3342080).

[38] Ryan Marcus, Olga Papaemmanouil, “WiSeDB: A Learning-based Workload Management Advisor for Cloud Databases,” *PVLDB*, 9(10), 2016, 780–791. DOI: [10.14778/2977797.2977804](https://doi.org/10.14778/2977797.2977804).

[39] Benjamin Hilprecht, Carsten Binnig, “Zero-Shot Cost Models for Out-of-the-box Learned Cost Prediction,” *PVLDB*, 15(11), 2022, 2361–2374. DOI: [10.14778/3551793.3551799](https://doi.org/10.14778/3551793.3551799).

[40] Peng Peng, Lei Zou, Lei Chen, Dongyan Zhao, “Query Workload-based RDF Graph Fragmentation and Allocation,” *EDBT 2016*. [EDBT OpenProceedings](https://openproceedings.org/EDBT/2016/). `[未确认：单篇 DOI 未从 proceedings 恢复]`。

[41] Abhay Priyadarshi, Krys J. Kochut, “WawPart: Workload-Aware Partitioning of Knowledge Graphs,” *IEA/AIE 2021*, LNCS 12798, 383–395. DOI: [10.1007/978-3-030-79457-6_33](https://doi.org/10.1007/978-3-030-79457-6_33).

[42] Peng Peng, Shichao Ji, M. Tamer Özsu, Lei Zou, “Minimum Motif-Cut: A Workload-aware RDF Graph Partitioning Strategy,” *The VLDB Journal*, 33, 2024, 1517–1542. [Springer journal page](https://link.springer.com/journal/778). `[未确认：DOI 未从当前可访问正文恢复]`。

[43] Robin Eschauzier, Ruben Taelman, Maximilian Morren, Ruben Verborgh, “Reinforcement Learning-based SPARQL Join Ordering Optimizer,” *ESWC 2023 Satellite Events*, LNCS 13998, 43–47. DOI: [10.1007/978-3-031-43458-7_8](https://doi.org/10.1007/978-3-031-43458-7_8).

[44] Yi Zhang, Yannis Chronis, Jignesh M. Patel, Theodoros Rekatsinas, “Simple Adaptive Query Processing vs. Learned Query Optimizers: Observations and Analysis,” *PVLDB*, 16(11), 2023, 2962–2975. DOI: [10.14778/3611479.3611502](https://doi.org/10.14778/3611479.3611502).

[45] Siqi Lyu, Lijie Ban, Zhen Wu, et al., “Text2GQL-Bench: A Text to Graph Query Language Benchmark,” arXiv:[2602.11745](https://arxiv.org/abs/2602.11745), 2026. 状态：预印本。

[46] Francesco Cazzaro, Jonas Kleindienst, Sergio Márquez Gómez, Ariadna Quattoni, “ZOGRASCOPE: A New Benchmark for Semantic Parsing over Property Graphs,” *Findings of EMNLP 2025*. [ACL Anthology search](https://aclanthology.org/). `[未确认：Anthology ID 未从当前记录恢复]`。

[47] Mehmet G. Ozsoy, Lior Messallem, Julien Besga, Giovanni Minneci, “Text2Cypher: Bridging Natural Language and Graph Databases,” *GenAIK 2025*, 100–108. [ACL Anthology official page](https://aclanthology.org/2025.genaik-1.11/).

[48] Yanlin Feng, Simone Papicchio, Sajjadur Rahman, “CypherBench: Towards Precise Retrieval over Full-scale Modern Knowledge Graphs in the LLM Era,” *ACL 2025*, 8934–8958. DOI: [10.18653/v1/2025.acl-long.438](https://doi.org/10.18653/v1/2025.acl-long.438); [ACL Anthology](https://aclanthology.org/2025.acl-long.438/).

[49] Aman Tiwari, Shiva Krishna Reddy Malay, Vikas Yadav, Masoud Hashemi, Sathwik Tejaswi Madhusudhan, “Auto-Cypher: Improving LLMs on Cypher Generation via LLM-supervised Generation-verification Framework,” *NAACL 2025 Short Papers*. [ACL Anthology official page](https://aclanthology.org/2025.naacl-short.53/).

[50] Vashu Chauhan, Shobhit Raj, Shashank Mujumdar, Avirup Saha, Anannay Jain, “Mind the Query: A Benchmark Dataset towards Text2Cypher Task,” *EMNLP 2025 Industry Track*, 1890–1905. DOI: [10.18653/v1/2025.emnlp-industry.133](https://doi.org/10.18653/v1/2025.emnlp-industry.133).

[51] Daniele Radicioni et al., “Investigating Large Language Models for Text-to-SPARQL Generation,” *KnowledgeNLP 2025*. [SPARQLGEN artifact](https://github.com/danrd/sparqlgen). `[未确认：正式论文完整作者与 Anthology ID 未从当前可访问记录恢复；仅用于界定任务，不承载关键性能结论]`。

[52] Jie Tan et al., “Can Large Language Models Be Query Optimizers for Relational Databases?” arXiv:[2502.05562](https://arxiv.org/abs/2502.05562), 2025. 状态：预印本；LLM-QO，非 graph/RPQ。

[53] Zhaoyang Li, Haibo Yuan, Hanchao Wang, Gao Cong, Lidong Bing, “LLM-R²: A Large Language Model Enhanced Rule-based Rewrite System for Boosting Query Efficiency,” *PVLDB*, 18(1), 2024, 53–65. [PVLDB official volume](https://www.vldb.org/pvldb/vol18.html).

[54] Zhaoyang Sun, Xuanhe Zhou, Guoliang Li, Xinyang Yu, Jianhua Feng, Yue Zhang, “R-Bot: An LLM-based Query Rewrite System,” *PVLDB*, 18(12), 2025, 5031–5044. [PVLDB official volume](https://www.vldb.org/pvldb/vol18.html).

[55] Srinath Dharwada, Harshit Devrani, Jayant R. Haritsa, Hakan Doraiswamy, “LITHE: A Query Rewrite Advisor using LLMs,” *EDBT 2026*, 233–246. [EDBT OpenProceedings](https://openproceedings.org/). 状态：正式会议论文；非 graph/RPQ。

[56] Jiarui Lao et al., “GPTuner: A Manual-Reading Database Tuning System via GPT-Guided Bayesian Optimization,” *PVLDB*, 17, 2024, 1939–1952. [PVLDB official volume](https://www.vldb.org/pvldb/vol17.html).

[57] Xuanhe Zhou et al., “D-Bot: Database Diagnosis System using Large Language Models,” *PVLDB*, 17(10), 2024, 2514–2527. [PVLDB official volume](https://www.vldb.org/pvldb/vol17.html); [artifact](https://github.com/TsinghuaDatabaseGroup/DB-GPT).

[58] Jian Chen et al., “DBA-Bench: A Production-Fidelity Benchmark for LLM-Based Database Operations Agents,” arXiv:[2607.22165](https://arxiv.org/abs/2607.22165), 2026. 状态：预印本；用于 agent safety 反证。

[59] 刘佳璇，《面向复杂图查询的分布式算法研究》，本科毕业论文，2026，本地提交稿：`20221060123-刘佳璇-面向复杂图查询的分布式算法研究.docx`。证据位置：算法设计与实现章节、实验章节及附录代码；状态：未公开学位论文，本报告直接核读 OOXML 正文、表格和 70 页渲染结果。

[60] Kento Miura, Toshiyuki Amagasa, Hiroyuki Kitagawa, “Accelerating Regular Path Queries using FPGA,” *ADMS 2019*, 47–54. [Official workshop PDF](https://www.adms-conf.org/2019-camera-ready/miura_adms19.pdf). 状态：正式 workshop paper；非 GPU。

[61] Seohyeon Kim, Sungwoo Park, Min-Soo Kim, “cuRPQ+: A System for Interactive Path-Aware Querying Beyond Plain CRPQs,” *PVLDB*, 19(12), 2026, 4698–4701. DOI: [10.14778/3827998.3828100](https://doi.org/10.14778/3827998.3828100). 状态：VLDB 2026 demo、cuRPQ 同组后继。
