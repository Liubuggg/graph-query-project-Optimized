# GPU RPQ/CRPQ 核心路线与 cuRPQ 独立核验

> 检索截点：2026-09-07（Asia/Shanghai）。本文件是独立研究笔记，不是最终报告。核心判断采用“直接证据 / 强邻近 / 弱邻近 / 研究设想”四级口径；“未检得”不等于数学意义上的不存在。

## 摘要性判断

在对 `GPU/CUDA/GPGPU + regular path query/RPQ/CRPQ/property path/navigational query`、`automata/product graph + GPU`、`GraphBLAS + RPQ`、`single-source/all-pairs`、`multi-GPU/distributed RPQ` 等异名组合进行宽搜、窄搜及前后向引文追踪后，**截至检索日，没有检得早于 cuRPQ、且同时满足“GPU 上直接实现标准 RPQ/CRPQ 端点对语义”的正式论文**。这一结论有两类相互独立的支持：cuRPQ 自身在摘要和引言作出限定为 “to the best of our knowledge” 的声明；更重要的是，2025 年 LSGDA 的 LARPQ 论文虽已把 RPQ 写成稀疏线性代数并讨论 GraphBLAST，却在结论中明确把“是否用 GPGPU 加速本算法”列为未来工作（p. 8 / PDF lines 1046–1049），说明其正式实现与实验仍是 CPU SuiteSparse:GraphBLAS。

但更宽的“首个 RPQ 专用硬件加速”说法不成立：2019 年已有 FPGA RPQ，2024 年 DAC 的 Moctopus 与 2025 年 TPDS 的 PimBeam 已在 UPMEM/PIM 上直接执行 batch RPQ。故 cuRPQ 的稳健新颖性表述应限定为：**首个检得的、面向标准 RPQ 且扩展到 CRPQ、以 GPU 为主要路径探索执行器的系统框架**；不应扩成“首个并行/分布式/异构/专用硬件 RPQ 系统”。

cuRPQ 的性能主张在作者实验条件内有原文支撑，但标题式的“orders of magnitude / without OOM”需要附条件：最高 4,945×、269× 是特定 query/dataset 上相对 CPU baseline 的峰值；实验使用双路 16-core AMD EPYC 7302、1 TB RAM、RAID-0 SSD、单张 A100 80 GB，cuRPQ 默认只给 24 GB GPU buffer。主图中的 CPU 系统大量 timeout/OOM/错误答案会放大最大 speedup；小批量 single-source 时 cuRPQ 反而慢于 DuckDB。Figure 18(b) 报告 2–3 GPU 加速，却没有说明新增 GPU 的型号、显存、互连、PCIe/NVLink 拓扑或是否仍在同一主机；这与 Section 8.1 只声明“一张 A100”形成可复现性缺口。

## 1. 冻结的研究问题与范围

- **RQ1**：cuRPQ 之前是否存在直接 GPU RPQ/CRPQ 工作，或以 property path、navigational query、formal-language-constrained path、GraphBLAS/product graph 等异名出现的等价工作？
- **RQ2**：cuRPQ 的新颖性、baseline 公平性、性能数字、OOM/timeout、single-source/all-pairs、materialization 与 multi-GPU 主张，分别在什么条件下成立？
- **RQ3**：GPU transitive closure、iterative relational algebra、GraphBLAS、multi-hop/subgraph query、分布式 RPQ 等邻近路线，哪些是可复用机制，哪些不能被写成直接先例？

纳入：标准 walk/reachability 端点对语义的 RPQ/2RPQ/CRPQ；SPARQL property path；静态、流式、单源、全对、多机；直接专用硬件；能明确支撑 GPU 映射的相邻工作。排除为“直接先例”：仅 shortest path、k-hop、subgraph isomorphism、triangle listing、纯 transitive closure、纯通用 GPU DB primitive，除非论文明确支持一般正则表达式/NFA 约束。

## 2. 检索与 snowballing 记录

### 2.1 宽搜

检索组合包括：

- `"regular path query" GPU/CUDA/GPGPU`，`"conjunctive regular path query" GPU`；
- `SPARQL property path GPU`，`navigational graph query GPU`；
- `automata/product graph + GPU graph traversal`；
- `GraphBLAS/LAGraph + RegularPathQuery/RPQ`；
- `single-source/all-pairs RPQ + GPU`；
- `distributed/multi-GPU RPQ`，以及 `processing-in-memory/FPGA RPQ` 作为反例搜索。

宽搜首先定位 cuRPQ、LARPQ/LAGraph、Moctopus/PimBeam、GraphBLAST 与分布式 RPQ；“GPU RPQ”精确检索未返回早于 cuRPQ 的同任务论文。

### 2.2 窄搜与后向追踪

从 cuRPQ references 定向核验：Ring-RPQ、WavePlan/Waveguide、LM-SRPQ、Pacaci streaming RPQ、Pang 等的 materialized view、FPGA RPQ、GPU transitive closure、iterative RA、GFlux、INFINEL、cuMatch、cuTS。关键发现是：cuRPQ 的 related work 覆盖 CPU automata/algebra、streaming 与相邻 GPU 图查询，却**没有引用直接 RPQ 的 Moctopus/PimBeam PIM 线**；这不推翻“GPU 首例”，但削弱其对“硬件加速全景”的完整性。

### 2.3 前向追踪

正式可核验的直接后继至少包括同组 PVLDB 2026 demo **cuRPQ+**，它把 length bound、word-equality、prefix/suffix 等 path-aware 约束带到 GPU 系统层。另有 2026 PVLDB **A Unified Query Planning Framework for Conjunctive Regular Path Queries**，提出 hypergraph 模型、六类算子与 cost-based plan enumeration；它不是 GPU 工作，也没有作为 cuRPQ 的 baseline，但其 plan space 是比“逐 RPQ atom 物化后 WCOJ”更强的 CRPQ 优化参照。

检索源：arXiv、ACM/SIGMOD 官方页面、PVLDB/VLDB 官方 PDF/会议页、IEEE/作者机构页、USENIX 官方页、DBLP、Crossref/DOI 元数据、GitHub 官方 API。正式结论优先依赖论文 PDF、出版社/会议或作者机构原始页面；DBLP/检索索引只用于补全书目信息和引文网络。

## 3. Evidence matrix

### 3.1 直接 RPQ/CRPQ 与最强边界案例

| 工作 | 证据级别 | 任务与执行路线 | 单源/全对；CRPQ | 平台 | 与 cuRPQ 的关系 | 关键证据位置 |
|---|---|---|---|---|---|---|
| **cuRPQ** (Park, Kim, Kim, 2026) | 直接证据 | NFA/数据图同步遍历，即隐式 product graph；hop-limited level-wise DFS；on-demand visited segments；GPU exploration + CPU batch-incremental materialization (BIM)；物化后 WCOJ | 单源与全对 RPQ；CRPQ | GPU+CPU；默认单 A100，另报 2–3 GPU | 当前检得的首个直接 GPU RPQ/CRPQ 框架 | p.1 abstract；pp.1–2 intro；§2.2–2.3；§4–7；§8；Fig.12–18；arXiv lines 8–22 |
| **PimBeam** (Kong et al., 2025) | 强邻近（任务直接、平台不同） | 在 UPMEM PIM modules 执行 batch RPQ，PIM-side filtering、dynamic partition、CPU/PIM 分工 | 典型 fixed-source 多 hop/batch RPQ；未支持 CRPQ | PIM，不是 GPU | 证明 cuRPQ 不是首个 RPQ 专用硬件/异构加速；不是 GPU 直接先例 | TPDS pp.1042–1057；PDF p.1043 contributions/background；DOI 10.1109/TPDS.2025.3547365 |
| **Moctopus** (Ma et al., 2024) | 强邻近（任务直接、平台不同） | PIM-friendly dynamic graph partition；batch RPQ 与 updates；matrix-based plan | batch RPQ；未见 CRPQ | PIM，不是 GPU | 早于 cuRPQ 的直接 RPQ accelerator；cuRPQ 未引用 | DAC paper abstract/§1；pp.89:1–89:6；DOI 10.1145/3649329.3656235 |
| **Accelerating Regular Path Queries using FPGA** (Miura, Amagasa, Kitagawa, 2019) | 强邻近（任务直接、平台不同） | 将 RPQ 编译为 FPGA 流水线；覆盖标签/逆、连接、并、有限递归等正则构造并枚举端点对 | RPQ；无 CRPQ | FPGA，不是 GPU | 更早的直接 RPQ 专用硬件先例；报告小/大数据上最高 23.6×/4.61×，故“首个硬件加速 RPQ”不成立 | ADMS@VLDB 2019 official PDF，pp.47–54，尤其 abstract、§3–4 |
| **An FPGA-based Accelerator for RPQs over Edge-labeled Graphs** (Miura et al., 2022) | 强邻近（任务直接、平台不同） | 面向 edge-labeled graph 的 FPGA RPQ accelerator，是 2019 路线的正式扩展 | RPQ；无 CRPQ | FPGA，不是 GPU | 再次确认 GPU novelty 只能按设备类型限定，不能外推到 accelerator novelty | IEEE Big Data 2022，pp.415–422；DOI 10.1109/BigData55660.2022.10020406 |
| **Single-Source RPQ in Terms of Linear Algebra / LARPQ** (Belyanin, Suvorov, Grigorev, 2025；preprint 2024) | 直接任务，CPU 实现 | BFS 风格同步遍历 graph automaton 与 query NFA；SuiteSparse:GraphBLAS/LAGraph | single-source/single-destination 2-RPQ；无 CRPQ | 12-core Ryzen CPU；GPU 是 future work | 最危险的“异名 GPU 先例”，但原文排除：现有实现是 CPU，GPGPU 待研究 | PDF p.1 lines 13–34, 69–96；p.5 lines 698–741；p.8 lines 1007–1053 |
| **Ring-RPQ / Optimizing RPQs over a Compact Graph Representation** (Arroyuelo et al., 2024) | 直接证据 | automata/product-graph traversal over ring index/wavelet tree | RPQ；cuRPQ baseline 不支持 CRPQ | CPU in-memory | cuRPQ 的直接 automata baseline；作者为并行比较自行扩展到每核不同 source | cuRPQ §8.1 pp.10–11；Ring-RPQ DOI 10.1007/s00778-023-00811-2 |
| **RPQ-matrix / Evaluating RPQs on Compressed Adjacency Matrices** (Arroyuelo, Gómez-Brandón, Navarro, 2023/2025) | 直接证据 | 把 regex AST 翻译为 Boolean sparse-matrix 运算；支持 source/destination 优化 | single-source、single-destination、all-pairs；无 CRPQ | CPU compact/GraphBLAS variants | cuRPQ 没有直接比较；LARPQ 对它有系统比较 | arXiv 2307.14930 abstract；LARPQ PDF p.5 lines 676–723；VLDBJ 34(1), art.2 |
| **WavePlan / Query Planning for Evaluating SPARQL Property Paths** (Yakovets, Godfrey, Gryz, 2016) | 直接证据（CPU planning） | FA 与 α-RA 的统一 plan space；mixed plans、reverse、start-in-the-middle、sub-RPQ materialization | RPQ/property path；可嵌入更大 SPARQL query | CPU | cuRPQ 采用其 plan representation，并在 GPU 后端实现部分 materialization/reuse 策略 | SIGMOD 2016 pp.1875–1889；cuRPQ §2.3 p.3、§6.2 pp.8–9；DOI 10.1145/2882903.2882944 |
| **Materialized View Selection & View-Based Query Planning for RPQs** (Pang et al., 2024) | 直接证据（CPU planning） | memory-budgeted MVS；AODC plan representation；共享 subquery 物化 | workload/multi-RPQ；无 CRPQ GPU execution | CPU | 提供 cuRPQ 尚未做的跨 workload/offline view selection；cuRPQ 的 BIM 是执行期流式物化，不是同一问题 | PACMMOD 2(3), art.152, abstract/artifact；DOI 10.1145/3654955 |
| **A Unified Query Planning Framework for CRPQs** (Pang et al., 2026) | 直接证据（CRPQ planning） | composable hypergraph model；TI/KC/SJ/UNION/INV/SCAN；algebraic transformations + cost-based optimizer | CRPQ | MillenniumDB/Neo4j，CPU | 后于 cuRPQ；为 GPU CRPQ 提供更丰富 plan-space 参照，但当前不是 GPU 实现 | PKU 官方介绍；PVLDB 19(10):2686–2698；DOI 10.14778/3828612.3828624 |
| **cuRPQ+** (Kim, Park, Kim, 2026) | 直接证据（后继） | cuRPQ 上加入 interactive/path-aware constraints | beyond plain CRPQ：length、word equality、prefix/suffix | GPU | forward snowballing 的直接后继；不能用于证明原始 cuRPQ 的预先能力 | VLDB 2026 demos official list；PVLDB 19(12):4698–4701；DOI 10.14778/3827998.3828100 |

### 3.2 Streaming、distributed 与 multi-GPU

| 工作 | 证据级别 | 范式 | 与 cuRPQ 可比性 | 证据位置 |
|---|---|---|---|---|
| **Regular Path Query Evaluation on Streaming Graphs** (Pacaci, Bonifati, Özsu, 2020) | 直接证据，setting 不同 | 单 worker persistent RPQ，滑动窗口增量维护 | cuRPQ 做静态 snapshot，不直接支持 persistent RPQ；不能直接做吞吐 baseline | SIGMOD 2020 pp.1415–1430；DOI 10.1145/3318464.3389733；cuRPQ §9 p.14 |
| **LM-SRPQ** (Gou et al., 2024) | 直接证据，setting 不同 | intermediate-result materialization + real-time traversal，消除冗余状态 | 同样 materialization，但面向 streaming persistent RPQ，不是 GPU static all-pairs | PVLDB 17(5):1047–1059，abstract 与 Artifact Availability；DOI 10.14778/3641204.3641214 |
| **Distributed Asynchronous RPQs / RPQd** (Faltín et al., 2023) | 直接证据，分布式 CPU | distributed asynchronous pipelined DFT；可控内存、去重与终止 | 证明多机 RPQ 早已存在；与 cuRPQ 的 multi-GPU batch partition 是不同并行层次 | Middleware 2023 Industry pp.35–41；Oracle Labs official page；DOI 10.1145/3626562.3626833 |
| **DRPQ** (Zhang et al., 2025/2026) | 直接证据，分布式流式 | 按 initial matches 划分 partial tasks、动态 worker 分发、相似任务 grouping | 面向 streaming、multi-worker 吞吐；不是 GPU，也不做静态 all-pairs CRPQ | PACMMOD 3(6):317:1–27；SIGMOD 2026；DOI 10.1145/3769782 |
| **cuRPQ Figure 18(b)** | 直接证据但复现信息不足 | base-TG batches 分发到多个 GPU；1/2/3 GPU speedup 约为 Q1 1/1.7/2.4、Q2 1/1.8/2.5、Q7 1/1.9/2.9 | 展示单机多 GPU query-level scaling；未证明 distributed multi-node | cuRPQ p.14 Fig.18(b) 与正文；硬件总述 p.11 只写 one NVIDIA A100 |

### 3.3 GPU 强邻近与弱邻近：为何不能误写成直接 RPQ 先例

| 工作 | 级别 | 可复用机制 | 不能越界的原因 | 正式信息 |
|---|---|---|---|---|
| **Towards Iterative Relational Algebra on the GPU** (Shovon et al., 2023) | 强邻近 | CUDA hash join、fixed-point、union/projection fusion、dedup；用 transitive closure 评估 | 只实现单关系 transitive closure/Datalog kernel，没有 edge-label regex/NFA/product state，因此不是一般 RPQ | USENIX ATC 2023 pp.1009–1016；官方页报告最高 10.8× vs cuDF、3.9× vs Soufflé |
| **GraphBLAST** (Yang, Buluç, Owens, 2022) | 强邻近 | GPU sparse linear algebra、BFS 等 GraphBLAS primitives | 框架可承载 LARPQ，但论文未实现/评估 RPQ；LARPQ 反而明确写 GPGPU 为 future work | ACM TOMS 48(1), art.1, 1–51；DOI 10.1145/3466795 |
| **GFlux** (Oh et al., 2025) | 强邻近 | out-of-memory GPU multi-hop query；partition scheduling、host/GPU dynamic buffers | multi-hop pattern query 不等于任意 regex/NFA RPQ；未见 CRPQ 语义 | ICDE 2025 pp.932–945；DOI 10.1109/ICDE65448.2025.00075 |
| **INFINEL** (Park, Oh, Kim, 2024) | 强邻近 | unpredictable-large-output 的 chunk allocation 与 kernel stop/restart | 实验任务是 triangle listing；无 RPQ automaton/product graph | PPoPP 2024 pp.147–159；DOI 10.1145/3627535.3638490；公开 GitHub artifact |
| **cuMatch** (Park, Oh, Kim, 2025) | 强邻近 | GPU memory-efficient WCOJ、复杂 subgraph patterns；cuRPQ 的 CRPQ join 后端思想来源 | 处理有限图模式/WCOJ，不处理 RPQ atom 的 arbitrary-length path exploration | PACMMOD 3(3), art.143；DOI 10.1145/3725398；公开 GitHub artifact |
| **GPU transitive closure / APSP**（如 Katz & Kider 2008；Green et al. 2021） | 弱邻近 | all-pairs reachability、Boolean algebra、GPU frontier/synchronization | 仅单标签 `a*` 特例或 shortest paths；无法直接支持 concatenation/alternation/query automaton | cuRPQ §9 p.14 及 refs [37,42] |
| **GPU subgraph matching / distributed multi-GPU cuTS** | 弱邻近 | load balance、visited/frontier、multi-GPU task distribution | 固定大小 pattern/subgraph isomorphism，不是 arbitrary-length regular-language path | cuRPQ refs [72,82,84,88,89]；cuTS SC 2021 |

## 4. cuRPQ 机制核验

### 4.1 Automata / product graph

cuRPQ 遵循标准 automata-based RPQ：从每个起点和 RPQ automaton 初态出发，同步进行图边探索与 automaton transition；visited set 存储 `(data vertex, automaton state)`，即在 product graph 上遍历（§2.2，PDF pp.2–3）。这使其与 Ring-RPQ/LARPQ 在语义上同族，而与仅做 k-hop、triangle listing 或单标签 transitive closure 的 GPU 工作不同。

### 4.2 Single-source 与 all-pairs

框架同时覆盖 single-source 和 all-pairs，但设计目标和优势明显偏 all-pairs：起点 batch 默认可到 4,096，visited segment 以 `(starting vertex ID, automaton state, column ID)` 管理。实验承认 small-batch 单源时只用一个 thread block，**cuRPQ 比 DuckDB 慢**；到 128 起点才实现 9.2×（p.12，Fig.14）。因此不能把 4,945× 峰值推广为 single-source 性能。

### 4.3 WavePlan 与 materialization

WavePlan 统一 FA 与 α-RA 的优势，允许 base、reverse、loop-cache、start-in-the-middle 等 plan，并通过 sub-RPQ materialization/reuse 扩展纯流水 automata plan（cuRPQ §2.3）。cuRPQ 的 BIM 使用双 UR buffers，让 GPU exploration 与 CPU slice materialization 重叠；Table 8 在 SF=10 报告 CQ1 overlap 98.8%、CQ3 64.8%、CQ4 69.6%。它解决的是**执行期输出爆炸和显存容量**，不同于 Pang et al. 2024 针对 workload 的离线 materialized-view selection。

### 4.4 CRPQ

cuRPQ 先求各 RPQ atom 的 slice，再用 WCOJ-based CQ kernel 组合（Algorithm 1, lines 15–16）。它支持的 CRPQ benchmark 是从 LSQB 五个 CQ 改造：给部分边加入 transitive closure；这验证了混合“RPQ atom + join”，但不是覆盖任意现实 CRPQ workload 的全面 benchmark。2026 unified CRPQ planning framework 表明 plan enumeration/成本模型仍有明显拓展空间。

## 5. 性能、OOM/timeout 与公平性审计

### 5.1 精确实验条件

- 主机：2× AMD EPYC 7302（每颗 16 cores）、1 TB DDR4、4×6.4 TB PCIe SSD RAID-0；GPU：**one NVIDIA A100 80 GB**；Ubuntu 20.04.02、g++ 7.5.0、CUDA 11.6（p.11）。
- cuRPQ 默认 GPU buffer 24 GB：input 2 GB、segment 20 GB、UR 2 GB；不是把 A100 全部 80 GB 都给算法。
- RPQ 数据：LDBC SNB SF=1（4.0M vertices/22.4M edges）、SF=10（35.5M/219.4M）；StackOverflow 6M（22.1K/433.9K）、1Y（46.6K/1.3M）。LDBC Q7 输出从 39.4B（SF=1）到 2.4T（SF=10）（pp.10–11, Tables 2–3）。
- 主 RPQ baseline：DuckDB 1.2.2、Umbra commit `30b000783`、经作者扩展为多 CPU core 的 Ring-RPQ。CRPQ 只对 DuckDB/Umbra。
- 所有系统每次清 memory/OS cache、cold start；例外是 Ring-RPQ 预装入内存并排除 SSD→RAM loading，只计 query execution（p.11）。论文没有报告重复次数、方差/置信区间或能耗。

### 5.2 性能数字只在这些条件下成立

- RPQ：最高 **4,945× vs DuckDB**（Q6, SF=1）、**115× vs Umbra**（Q6, SF=1）、**269× vs Ring-RPQ**（Q7, SF=1）（p.11）。这些是峰值，不是 geometric mean。
- CRPQ：SF=1 最高 **420× vs DuckDB**（CQ1）、**23.2× vs Umbra**（CQ5）；SF=10 的 CQ4 为 20.7×/5.9×（p.12）。
- GPU utilization：active warps/scheduler 38.2–46.1%，active threads/warp 67.5–75.0%，DRAM throughput 0.3–0.8%，L2 hit 89.7–93.3%；作者据此判断 compute-dominant（p.13, Table 6）。
- Buffer ablation：Q5/SF=10 segment buffer 10/20/40/60 GB 时约 177.9/153.4/148.7/143.4 s；小 buffer 会降 batch、损失并行（p.14, Fig.17）。
- multi-GPU：Fig.18(b) 的 3-GPU speedup 对 Q1/Q2/Q7 约 2.4×/2.5×/2.9×；作者说明 Q1/Q2 因 load imbalance 偏离线性。

### 5.3 OOM、timeout、wrong answer

- Fig.12 定义 RPQ `T.O.` 为 **超过 1 小时**。DuckDB 在 SF=1 的 Q5/Q7 OOM，其余若干 timeout；SF=10 除非递归 Q4 外 DuckDB/Umbra 基本不能完成。Ring-RPQ 在 Q4/Q6/Q7 有实现错误，超过 3% missing result 才记 `W.A.`；SF=10 全部 timeout 或 wrong answer（pp.11–12）。
- small-batch Fig.14 timeout 是 **5 分钟**；Kùzu/RAPIDS 因不支持 transitive closure 被限 max hop=4，可能漏掉 ≥5-hop paths；Virtuoso 也因 duplicate exploration 被人为限 hop=4。它们与完整 arbitrary-length RPQ **不是语义等价 baseline**（pp.11–12）。
- CRPQ Fig.16 对 DuckDB timeout query 的 peak memory 是在 **2 小时观察窗**内报告；Umbra 在 CQ1/CQ2/CQ5 用尽 1 TB。cuRPQ 在这些测试中把 main memory 控制在 64 GB 内，并称最高 12.4×/至少 21.3× 更省内存（p.12）。这里的 2 小时与 Fig.12 的 1 小时是不同实验口径，应避免混写。
- “without out-of-memory errors”只能解释为**所列测试**中 cuRPQ 未 OOM。它依赖 CPU-side materialization、磁盘与固定 GPU buffers，不是输出规模无界保证。

### 5.4 baseline 公平性结论

| 维度 | 审计结论 |
|---|---|
| 直接 GPU baseline | 无；如果“首个 GPU RPQ”成立，这是可解释的，但也意味着 GPU superiority 不是对同平台算法的 A/B 对照。 |
| CPU 资源 | CPU baseline 可用全部 32 cores/1 TB；cuRPQ 默认仅 24 GB GPU buffers。容量上没有压低 CPU，但 GPU/CPU 代际、带宽与成本未归一。 |
| I/O | cold-start 原则总体一致，但 Ring-RPQ 特许预载并排除 loading；这实际上偏向 Ring-RPQ，而非 cuRPQ。论文没有足够细分说明 cuRPQ 各阶段 I/O 是否全部计入每个柱。 |
| Ring-RPQ 修改 | 作者自行做 source-level 多核扩展，且 baseline 本身在若干 query 返回错误；269× 峰值因此不是对公开原版可直接复现的比较。 |
| 语义 | DuckDB/Umbra 主实验做完整 all-pairs；small-batch Kùzu/RAPIDS/Virtuoso 被限 4 hops，存在漏解，不能据此作完整 RPQ 性能排名。 |
| workload | RPQ pattern 来自 streaming 研究并称覆盖 Wikidata recursive patterns；CRPQ 是把 LSQB CQ 人工加 closure。代表性有依据，但 CRPQ 只有 5 条且非原生日志。 |
| 统计 | 未报告多次运行、误差条或显著性；峰值 speedup 应保留 query/dataset 条件。 |
| 缺失强 baseline | LARPQ/RPQ-matrix/MillenniumDB、Moctopus/PimBeam 未纳入。前两者更偏 single-source/CPU，后两者是 PIM，不能直接替代 all-pairs GPU baseline，但应在 related work/边界讨论中出现。 |

## 6. Figure 18 三 GPU 的硬件说明缺口

这是需要在最终报告中明确点出的复现风险：

1. §8.1 的唯一硬件声明是 “**one NVIDIA A100 GPU with 80 GB of memory**”（PDF p.11）。
2. §8.5/Fig.18(b) 又报告 1、2、3 GPUs 的 scaling（PDF p.14），但正文只说 concurrently dispatch batches of base-TGs。
3. 未报告：额外两卡是否同为 A100 80 GB、PCIe 还是 SXM、NVLink/NVSwitch/PCIe topology、每卡 buffer 配置、是否同主机、CPU/SSD 是否变更、GPU 间是否通信、计时是否包含调度和数据复制。
4. 因此可接受的结论仅是“作者在未完整披露的 3-GPU 配置上观察到最多约 2.9×”；不能据此写成“跨节点 distributed GPU 线性扩展”。

## 7. 代码与数据可复现性

- cuRPQ arXiv 页面给出 PDF/TeX source，但没有明确 code repository；论文 PDF 也没有 `Artifact Availability` 或 GitHub 链接。
- 2026-09-07 对 GitHub 官方 repository search 查询 `cuRPQ` 仅返回无关的 `BenAgPa/CurpQR`；作者 Sungwoo Park 的公开账户 `hellogaon` 列出 INFINEL 与 cuMatch，但未列出 cuRPQ。**结论：截至截点未检得公开 cuRPQ 实现；这不是证明私有/补充 artifact 不存在。**
- 数据源可获得：LDBC SNB、SNAP StackOverflow 均公开；但复现实验仍需作者的精确 query labels、LSQB→CRPQ 变换、WavePlan 选择、Ring-RPQ 并行补丁、buffer/slice 参数和 ground-truth 脚本。
- 对比之下，LM-SRPQ 的 PVLDB 首页明确给出 source/data artifact；LARPQ 给出 `SparseLinearAlgebra/la-rpq`；Pang 2024 的 ACM 页面列出 source code、Wikidata dataset 与 README；INFINEL/cuMatch 也有作者 GitHub。因此 cuRPQ 当前 artifact 透明度低于这些邻近工作。

## 8. 研究设想（不得当作现有证据）

1. **GPU backend for LARPQ/GraphBLAST**：LARPQ 已有 clean matrix/NFA formulation，GraphBLAST 已有 GPU sparse primitives；但 LARPQ 原文明确说 GPU 是否有益尚待研究。可做同一 query suite、同一语义、CPU SuiteSparse vs GraphBLAST/cuSPARSE 的公平实验。
2. **Unified CRPQ optimizer + cuRPQ execution**：把 Pang et al. 2026 的六算子/代数变换和成本模型接到 cuRPQ，比较 base/reverse/start-in-middle/materialize/WCOJ 的全 plan space，而不是只证明手工/有限策略可运行。
3. **真正 distributed multi-GPU**：将 RPQd/DRPQ 的 task decomposition/grouping 与 cuRPQ 的 base-TG batch 调度结合，显式建模跨节点通信、GPU topology、visited-state ownership 和 result materialization。
4. **公平 accelerator benchmark**：固定 RPQ semantics、datasets、query logs 与 output counting/materialization policy，比较 A100/H100 GPU、UPMEM PIM、FPGA、CPU GraphBLAS；同时报告 latency、throughput、energy、hardware cost、OOM/timeout。
5. **output-sensitive + spill-aware RPQ/CRPQ**：把 2025 output-sensitive RPQ 理论、BIM 与 compact/factorized path/result representation 结合，避免把“成功产生 trillions of logical results”误等同于完全枚举/存储所有 tuples。

## 9. 对三个 RQ 的回答

- **RQ1**：未检得 cuRPQ 前的直接 GPU RPQ/CRPQ 正式论文；最接近的 LARPQ 是 CPU 实现并把 GPGPU 留作 future work。此前确有 FPGA 与 PIM 直接 RPQ，以及 GPU transitive closure/Datalog/GraphBLAS/multi-hop/subgraph 系统，所以 novelty 必须限定为 GPU+RPQ/CRPQ 的交集。
- **RQ2**：cuRPQ 的 automata/product-graph、all-pairs、BIM、WavePlan 集成和测试集内无 OOM 均有原文支撑；4,945×/269× 是特定峰值，受 baseline timeout/OOM/WA、语义限制和硬件异构影响。单源并不占优；3-GPU 结果缺完整硬件说明。
- **RQ3**：GPU iterative RA/GraphBLAST/GFlux/INFINEL/cuMatch 提供 fixed-point、sparse algebra、out-of-memory、large-output/WCOJ 等可复用机制；distributed RPQ 提供 task placement。但没有 regex automaton/product-state 与完整 distinct endpoint-pair 语义的工作只能标作邻近，不可写成 cuRPQ 的直接前驱。

## References（已核验书目信息）

1. Sungwoo Park, Seohyeon Kim, Min-Soo Kim. **cuRPQ: A High-Performance GPU-Based Framework for Processing Regular and Conjunctive Regular Path Queries.** Proceedings of the ACM SIGMOD International Conference on Management of Data / PACMMOD, 2026. DOI: [10.1145/3802033](https://doi.org/10.1145/3802033). arXiv: [2602.20748](https://arxiv.org/abs/2602.20748). SIGMOD accepted-paper list: <https://2026.sigmod.org/sigmod_papers.shtml>.
2. Weihan Kong, Shengan Zheng, Yifan Hua, Ruoyan Ma, Yuheng Wen, Guifeng Wang, Cong Zhou, Linpeng Huang. **PimBeam: Efficient Regular Path Queries Over Graph Database Using Processing-in-Memory.** IEEE Transactions on Parallel and Distributed Systems 36(5):1042–1057, 2025. DOI: [10.1109/TPDS.2025.3547365](https://doi.org/10.1109/TPDS.2025.3547365). Author-hosted PDF: <https://venero.github.io/files/publications/2025-TPDS.pdf>.
3. Ruoyan Ma, Shengan Zheng, Guifeng Wang, Jin Pu, Yifan Hua, Wentao Wang, Linpeng Huang. **Accelerating Regular Path Queries over Graph Database with Processing-in-Memory.** DAC 2024, pp.89:1–89:6. DOI: [10.1145/3649329.3656235](https://doi.org/10.1145/3649329.3656235). arXiv: [2403.10051](https://arxiv.org/abs/2403.10051).
4. Georgiy Belyanin, Rodion Suvorov, Semyon Grigorev. **Single-Source Regular Path Querying in Terms of Linear Algebra.** VLDB 2025 Workshop on Large Scale Graph Data Analytics, 2025. Official PDF: <https://www.vldb.org/2025/Workshops/VLDB-Workshops-2025/LSGDA/LSGDA25_12.pdf>. Earlier arXiv: [2412.10287](https://arxiv.org/abs/2412.10287). Artifact: <https://github.com/SparseLinearAlgebra/la-rpq>.
5. Diego Arroyuelo, Adrián Gómez-Brandón, Aidan Hogan, Gonzalo Navarro, Javiel Rojas-Ledesma. **Optimizing RPQs over a Compact Graph Representation.** The VLDB Journal 33(2):349–374, 2024. DOI: [10.1007/s00778-023-00811-2](https://doi.org/10.1007/s00778-023-00811-2).
6. Diego Arroyuelo, Adrián Gómez-Brandón, Gonzalo Navarro. **Evaluating Regular Path Queries on Compressed Adjacency Matrices.** SPIRE 2023; extended in The VLDB Journal 34(1), article 2, 2025. arXiv: [2307.14930](https://arxiv.org/abs/2307.14930).
7. Nikolay Yakovets, Parke Godfrey, Jarek Gryz. **Query Planning for Evaluating SPARQL Property Paths.** SIGMOD 2016, pp.1875–1889. DOI: [10.1145/2882903.2882944](https://doi.org/10.1145/2882903.2882944).
8. Yue Pang, Lei Zou, Jeffrey Xu Yu, Linglin Yang. **Materialized View Selection & View-Based Query Planning for Regular Path Queries.** Proceedings of the ACM on Management of Data 2(3), article 152, 2024. DOI: [10.1145/3654955](https://doi.org/10.1145/3654955).
9. Yue Pang, Lei Zou, Angela Bonifati, M. Tamer Özsu, Xiaofang Zhou. **A Unified Query Planning Framework for Conjunctive Regular Path Queries.** Proceedings of the VLDB Endowment 19(10):2686–2698, 2026. DOI: [10.14778/3828612.3828624](https://doi.org/10.14778/3828612.3828624). PKU official summary: <https://mod.icst.pku.edu.cn/english/news/publications/aeb0bcd9f2dd4c98be3c92fff883c2d2.htm>.
10. Seohyeon Kim, Sungwoo Park, Min-Soo Kim. **cuRPQ+: A System for Interactive Path-Aware Querying Beyond Plain CRPQs.** Proceedings of the VLDB Endowment 19(12):4698–4701, 2026. DOI: [10.14778/3827998.3828100](https://doi.org/10.14778/3827998.3828100). Official demo listing: <https://vldb.org/2026/demonstrations.html>.
11. Anil Pacaci, Angela Bonifati, M. Tamer Özsu. **Regular Path Query Evaluation on Streaming Graphs.** SIGMOD 2020, pp.1415–1430. DOI: [10.1145/3318464.3389733](https://doi.org/10.1145/3318464.3389733).
12. Xiangyang Gou, Xinyi Ye, Lei Zou, Jeffrey Xu Yu. **LM-SRPQ: Efficiently Answering Regular Path Query in Streaming Graphs.** PVLDB 17(5):1047–1059, 2024. DOI: [10.14778/3641204.3641214](https://doi.org/10.14778/3641204.3641214). Official PDF: <https://www.vldb.org/pvldb/vol17/p1047-zou.pdf>.
13. Tomáš Faltín, Vasileios Trigonakis, Ayoub Berdai, Luigi Fusco, Călin Iorgulescu, Jinsoo Lee, Jakub Yaghob, Sungpack Hong, Hassan Chafi. **Distributed Asynchronous Regular Path Queries (RPQs) on Graphs.** Middleware 2023 Industry Track, pp.35–41. DOI: [10.1145/3626562.3626833](https://doi.org/10.1145/3626562.3626833). Oracle Labs official page: <https://labs.oracle.com/pls/apex/f?p=94065:10:104380051454679:10569>.
14. Siyuan Zhang, Kai Zhang, Zhenying He, Yinan Jing, Zhigang Zhao, X. Sean Wang. **DRPQ: Distributed Evaluation of Regular Path Queries On Streaming Graphs.** Proceedings of the ACM on Management of Data 3(6), article 317, 2025; SIGMOD 2026. DOI: [10.1145/3769782](https://doi.org/10.1145/3769782). Author PDF: <https://kay21s.github.io/DRPQ-SIGMOD2026.pdf>.
15. Ahmedur Rahman Shovon, Thomas Gilray, Kristopher Micinski, Sidharth Kumar. **Towards Iterative Relational Algebra on the GPU.** USENIX ATC 2023, pp.1009–1016. Official page: <https://www.usenix.org/conference/atc23/presentation/shovon>.
16. Carl Yang, Aydın Buluç, John D. Owens. **GraphBLAST: A High-Performance Linear Algebra-based Graph Framework on the GPU.** ACM Transactions on Mathematical Software 48(1), article 1, 2022. DOI: [10.1145/3466795](https://doi.org/10.1145/3466795).
17. Seyeon Oh, Heeyong Yoon, Donghyoung Han, Min-Soo Kim. **GFlux: A Fast GPU-Based Out-of-Memory Multi-Hop Query Processing Framework for Trillion-Edge Graphs.** ICDE 2025, pp.932–945. DOI: [10.1109/ICDE65448.2025.00075](https://doi.org/10.1109/ICDE65448.2025.00075).
18. Sungwoo Park, Seyeon Oh, Min-Soo Kim. **INFINEL: An Efficient GPU-Based Processing Method for Unpredictable Large Output Graph Queries.** PPoPP 2024, pp.147–159. DOI: [10.1145/3627535.3638490](https://doi.org/10.1145/3627535.3638490). Artifact: <https://github.com/hellogaon/INFINEL>.
19. Sungwoo Park, Seyeon Oh, Min-Soo Kim. **cuMatch: A GPU-based Memory-Efficient Worst-case Optimal Join Processing Method for Subgraph Queries with Complex Patterns.** Proceedings of the ACM on Management of Data 3(3), article 143, 2025. DOI: [10.1145/3725398](https://doi.org/10.1145/3725398). Artifact: <https://github.com/hellogaon/cuMatch>.
20. Kento Miura, Toshiyuki Amagasa, Hiroyuki Kitagawa. **Accelerating Regular Path Queries using FPGA.** 10th International Workshop on Accelerating Analytics and Data Management Systems Using Modern Processor and Storage Architectures (ADMS), 2019, pp.47–54. Official PDF: <https://www.adms-conf.org/2019-camera-ready/miura_adms19.pdf>.
21. Kento Miura, Ryohei Kobayashi, Toshiyuki Amagasa, Hiroyuki Kitagawa, Norihisa Fujita, Taisuke Boku. **An FPGA-based Accelerator for Regular Path Queries over Edge-labeled Graphs.** 2022 IEEE International Conference on Big Data, pp.415–422. DOI: [10.1109/BigData55660.2022.10020406](https://doi.org/10.1109/BigData55660.2022.10020406).

## 限制与自我对抗检查

- “无更早直接 GPU RPQ”是检索结论，不是可证明的全称命题；非英语论文、未索引 workshop、专利或闭源工业实现仍可能遗漏。
- 2026 年文献在检索日仍很新，Crossref/ACM/PVLDB 的 year/issue 与 conference year 可能采用不同编排；本文同时记录 DOI 与官方会议/卷期以便追溯。
- cuRPQ+ 是同组后继而非独立复现；截至截点未发现第三方复现实验。
- 反向命题也检查过：若把 “RPQ” 放宽成单标签 transitive closure 或任意 multi-hop，则早期 GPU 工作很多；但这种放宽会丢失 query automaton、label regex 和 distinct endpoint-pair 语义，不能诚实地反驳 cuRPQ 的窄口径 novelty。
