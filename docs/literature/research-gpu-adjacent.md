# GPU 数据库与图计算邻近路线：RPQ/CRPQ 的可迁移机制与证据边界

## 摘要

本文调查 GPU transitive closure、递归查询、图遍历、子图匹配、多路 join、显存越界、CPU–GPU 异构执行以及 multi-GPU 图处理，并只保留能够说明如何迁移到 regular path query（RPQ）或 conjunctive RPQ（CRPQ）的工作。证据呈现出一条清楚但尚未闭合的技术链：GPUJoin、GPUlog、VFLog 与 MNMGDatalog 已直接证明，半朴素 fixed-point、delta relation、去重、索引、物化和跨 GPU repartition 可以在 GPU 上组成递归关系代数执行器；Gunrock 与 GraphBLAST 证明 frontier、visited mask、push/pull 与负载均衡是单源 RPQ 的成熟邻近机制；cuMatch、早期 GPU Leapfrog Triejoin 和 G2Miner 则为 CRPQ 的多原子合取与交集调度提供机制。真正的空白不是“GPU 能否做可达性”，而是**如何把自动机状态、递归 delta、多路合取、结果物化和越界执行放进同一个、端到端计时且可复现的 RPQ/CRPQ 系统**。现有论文常只测 unlabeled BFS、普通 transitive closure 或固定小模式，且计时口径经常排除装载、预处理或 CPU–GPU 传输；因此不能把 kernel speedup 直接解释为图查询系统 speedup。

## 1. 研究问题与证据标尺

本调查回答三个问题：

- **RQ1：** 哪些 GPU 机制可以直接或经有限改造迁移到 RPQ/CRPQ？
- **RQ2：** 这些性能主张在什么硬件、数据、baseline、预处理/传输/物化、OOM/timeout 与代码可用性条件下成立？
- **RQ3：** 哪些缺口仍阻止端到端 GPU RPQ/CRPQ 系统形成？

证据等级按“与 RPQ/CRPQ 语义距离”而非论文质量划分：

- **直接证据：** 论文执行 transitive closure、reachability 或通用递归 Datalog；把 labeled edge 编码成谓词或 product-graph state 即可表达 RPQ。
- **强邻近：** 论文执行 BFS/SSSP/图模式或多路 join，且其 frontier、mask、intersection 或 join 机制能逐步映射到 RPQ/CRPQ。
- **弱邻近：** 论文主要解决显存、传输、异构或分布式运行时；只有在已有 RPQ/CRPQ operator 后才可迁移。
- **研究设想：** 文献没有实现，本文基于已验证机制提出组合路径；不得当成已有结果。

## 2. 检索与纳入方法

检索于 2026-09-07 进行。宽搜覆盖 `GPU transitive closure / recursive query / Datalog / reachability / BFS direction optimization / frontier / subgraph matching / multi-way join / WCOJ / unified memory / out-of-core graph / heterogeneous CPU GPU / multi-GPU graph`；窄搜使用发现的系统名 GPUJoin、GPUlog、VFLog、MNMGDatalog、Gunrock、Enterprise、GraphBLAST、Anti-Section TC、Subway、Scaph、HyTGraph、TOTEM、G2Miner 与 cuMatch。来源优先级为论文原文、USENIX/ACM/IEEE/AAAI 官方页面、作者公开 PDF 和官方代码仓库；只凭二手摘要且无法核验方法细节的候选未进入核心结论。

纳入标准是论文至少满足一项可操作迁移：① 实现 fixed-point / TC / reachability；② 暴露 frontier、visited/mask、push/pull 或 worklist；③ 把图模式变成 adjacency intersection 或 multi-way join；④ 处理递归中间关系的显存、物化或跨设备交换。纯 GNN、普通 OLAP join、无图或无递归联系的 GPU 工作被排除。最终核心语料 16 篇；其中直接证据 5 篇、强邻近 7 篇、弱邻近 4 篇。由于若干论文未公开统一端到端口径，表中明确写“未报告”，不以缺失值推断性能。

## 3. Taxonomy：按执行语义而非按系统分类

| 分支 | 核心状态 | GPU 原语 | 对 RPQ/CRPQ 的作用 | 主要风险 |
|---|---|---|---|---|
| A. 递归关系代数 | `full`, `delta`, `new` relations | join、projection、sort/unique、merge、fixed-point | RPQ product graph 与 CRPQ 各 path atom 可编译为递归规则 | 中间结果爆炸、每轮分配/去重 |
| B. Frontier 图遍历 | active frontier + visited/state mask | advance、filter、push/pull、load balancing | 单源/批量 RPQ 的 `(vertex, automaton-state)` 扩展 | 标签/状态增大 frontier；DFS 分歧严重 |
| C. 合取与模式枚举 | partial embeddings / variable domains | set intersection、multi-way join、WCOJ | CRPQ 的共享变量、环与多 atom 合取 | 输出敏感；embedding table OOM |
| D. 越界与异构执行 | active partitions / resident cache | compaction、zero-copy、UM、stream overlap | 图与 automaton/product relation 超显存时继续执行 | PCIe/page fault、stale computation |
| E. Multi-GPU 固定点 | partitioned delta + ownership | all-to-all、GPU-direct、local dedup/aggregate | 大规模 RPQ/CRPQ 的跨分区状态传播 | 通信/计算比低、全局终止与去重 |

这五类在执行阶段基本互斥，但系统可以跨类：MNMGDatalog 横跨 A/E，GraphBLAST 横跨 B/C，Scaph/HyTGraph 横跨 B/D。空白单元是 **C+D+E 的组合**：检索中没有发现既支持 CRPQ/WCOJ、又能 out-of-core、还能 multi-GPU fixed-point 的完整系统。

## 4. 递归关系代数：离 RPQ 最近的路线

GPUJoin 直接把 transitive closure 写成 `T_full ⋈ T_delta` 的半朴素迭代：初始边进入 delta，每轮先两遍计算 join size 与 offsets，再生成结果；join 与 projection 融合，随后 sort/unique 去重、merge 到 full，直到关系大小不再变化 [1]。GPUlog 延续该语义，但用 HISA（hash-indexed sorted array）保留有序范围访问，以 temporal materialization 把多段 join 拆成能占满 GPU 的 kernels，并用 eager buffer management 摊销每轮重新分配与复制 [2]。二者相比，GPUJoin 已给出 RPQ 的最短迁移路径，而 GPUlog 更接近可支持 CRPQ 的通用后端：前者明确专化 reachability，后者还评估 same-generation 的 n-way body 和 context-sensitive program analysis。

VFLog 将递归关系改为 column-oriented GPU representation，覆盖 join、copy、deduplication 与 fixed-point [3]；与 GPUlog 的 row/HISA 路线相比，它以更好的 SIMD locality 换取未压缩列和 surrogate column 的额外显存。MNMGDatalog 则把单 GPU delta 扩展为分区关系：每轮 join 后按目标 GPU 排序/分桶，使用 CUDA-aware MPI all-to-all 直接交换 GPU buffers，再做本地 materialization 和 recursive aggregation [4]。这说明大规模 RPQ 可把 `(source, vertex, automaton-state)` 依 owner 分区，但 CRPQ 的共享变量会引入多键 repartition，不能直接套用单键 TC 结果。

Anti-Section TC 把 closure 看成动态边插入，用 anti-section 操作寻找新可达边，并借 Hornet 批量插入 [5]。它与 GPUJoin 的差别是：前者从 dynamic graph/edge generation 降低 closure footprint，后者从 relational delta/dedup 控制重复。对于全对端点 RPQ，二者可以组合成“按 automaton transition 产生候选 + 批量插入 product edges”；但该组合是研究设想，不是论文已验证系统。

### 4.1 直接迁移蓝图

对正则表达式构造 NFA `A=(Q,Σ,δ)`，将 GPU 关系从 `Reach(u,v)` 提升为 `Reach(u,v,q)`，或在单源模式用 frontier `(v,q)`。label predicate 先筛边，transition table 决定下一状态；每轮只以 `delta` 参与 join，候选 `(v,q')` 用 sort/unique 或 visited bitmap 去重。接受态投影出 endpoint pairs。CRPQ 则对每个 path atom 得到 endpoint relation，再以共享变量做 WCOJ；更激进的方案是在递归内部共享 variable bindings，但目前没有被纳入文献直接验证。

## 5. Frontier、worklist、visited 与方向优化

Gunrock 的 data-centric abstraction 以 vertex/edge frontier 为中心，提供 `advance`、`filter`、`compute` 和 segmented intersection；BFS 的 advance 枚举邻居，filter/atomic visited 抑制重复，细粒度策略处理高度倾斜 [6]。Enterprise 同样做 top-down/bottom-up 切换，但进一步以无争用且无重复的 frontier queue、按 degree 分类的线程映射以及 hub shared-memory cache 优化方向切换 [7]。GraphBLAST 把相同逻辑写成 Boolean semiring 上的 sparse matrix-vector multiply：输入稀疏度选择 push/pull，visited 的 complement mask 同时表达“不要再次计算”的 output sparsity [8]。三者共同支持 RPQ product graph；区别在于 Gunrock/Enterprise 更适合定制 `(vertex,state)` kernel，GraphBLAST 更适合把 label-specific adjacency matrices 与 automaton transition 写成可组合 masked algebra。

方向优化不能无条件迁移。普通 BFS 的 pull 只需判断未访问顶点是否有 frontier parent；RPQ pull 还必须匹配 label 与 automaton predecessor state，可能需要每个 label/state 的 transpose index。状态数或 label 数多时，pull 的索引 footprint 和无效探测可能吞掉收益。因此应以“active transition edges 与尚未访问 product states”的成本模型切换，而不能复用只看 `|frontier|` 的 BFS 阈值。

DFS/backtracking 在 GPU 上容易出现 warp divergence 与不合并访问；Gunrock 的子图匹配讨论也指出递归 matching order 难映射，并以 filtering + joining 替代深度递归 [6]。因此 RPQ 的 bounded/simple-path 语义若需要 path history，纯 DFS 并非成熟捷径；应优先使用显式 worklist、层次 frontier 或任务分裂。检索中未发现可直接支持 arbitrary-path witness enumeration 且系统性优于 frontier 的 GPU DFS 证据。

## 6. CRPQ：subgraph matching 与 GPU multi-way join

Gunrock 的模式匹配先按 label/degree 过滤候选，再以 advance/filter 收集 candidate edges，最终做 optimized set intersection [6]；早期 GPU relational graph processing 已实现 GPU Leapfrog Triejoin 与 adaptive multi-predicate hash join，说明环形图模式可避免二元 join 的最坏中间结果 [9]。cuMatch 更进一步，把 regular、negative 和 optional edges 放入单个 memory-efficient WCOJ，并用 partition format、scheduling 和 task fusion 抑制中间数据爆炸 [10]。这些机制对 CRPQ 的迁移是明确的：先把每个 RPQ atom 物化或流化为 endpoint relation，再按共享变量排序/建 trie，并以 WCOJ 做全体 atom 的合取。

G2Miner 虽然解决的是 motif/pattern mining 而非 path semantics，但其 GPU-centric on-demand exploration、局部 intersection 与跨 1–8 GPU 的 customized scheduling，给 CRPQ 的 skew-aware task queue 和 embedding-table 分片提供强邻近证据 [11]。然而固定小 pattern 的 embeddings 与 RPQ endpoint relation 不同：后者可能是二次规模且来自递归 fixed-point。故 G2Miner 的线性 multi-GPU scaling 不能外推到 CRPQ，除非实验同时纳入 closure materialization 和跨 atom repartition。

INFINEL 针对“输出大小不可预测且远超 GPU buffer”的 graph query，不先做 count/precompute，而以 chunk allocation table、thread-block segmentation 和 CPU–GPU double buffering 流式排出结果 [17]。公开 artifact 的代表性条件是 A100 80GB、主存 1TB、PCIe SSD 6.4TB，GPU output buffer 固定 16GB；在 RMAT24–27 上总输出从 142.5GB 到 2.0TB，INFINEL-SD 对应运行时间为 12、24、65、170 秒。该数字只说明 triangle listing 的流式物化能力，不能当作 CRPQ 时间；可迁移之处是 CRPQ endpoint/binding relation 也具有不可预测的大输出，因而需要“不先计数、边生成边 drain”的 allocator 与 pipeline。

GFlux 直接瞄准单机 SSD+GPU 的 out-of-memory multi-hop pattern query，以 graph format、storage-partition access scheduling、host/GPU dynamic buffer management 处理 trillion-edge graphs [18]。它比 Subway/HyTGraph 更接近 CRPQ 的多跳模式语义，但当前可访问官方元数据只给出“相对 SOTA 提升速度与可扩展性”，没有足以复核的硬件、数据集、baseline 与分项时间；故本文只把其机制列为强邻近，不转述无条件 speedup。

## 7. Out-of-core、Unified Memory 与 CPU–GPU 异构路线

Subway 每轮只生成 active edges 的 SubCSR，传入 GPU 后可在局部收敛再同步，从而减少传输次数与体积 [12]；Scaph 不对所有 active partition 一视同仁，而按 value 将高价值子图整体搬运、低价值子图仅搬 active neighborhood，并以 differential scheduling 改善收敛 [13]。HyTGraph 的关键结论是没有单一传输方式占优：active ratio 高时 explicit filter/cudaMemcpy 较好，稀疏且访问分散时 zero-copy 或 compaction 更合适；它按每分区成本在 filter、compaction、zero-copy 间动态选取，并以多 CUDA stream 重叠 CPU compaction、传输和 kernel [14]。三者相比，Subway 强在“只传需要的边”，Scaph 强在“价值驱动的粒度”，HyTGraph 强在“逐轮自适应选择”。

对 RPQ，active set 应从 vertex 提升为 `(vertex,automaton-state)`，而待传边由当前 active transitions 决定；因此比普通 SSSP/BFS 更有机会进行 label-aware edge slicing。风险是异步局部收敛可能让同一 vertex 的不同 automaton states 看到 stale delta；对 set semantics 尚可依 monotonicity 收敛，对带 aggregation、shortest/simple-path 约束则必须证明一致性。TOTEM 的 CPU/GPU degree-aware partition 提供另一条弱邻近路线：高 degree 或不适合 GPU 的分区留 CPU，GPU 处理高吞吐部分 [15]；但静态二分会像 Scaph 实验所示出现严重负载失衡，RPQ 应按 query label/state 的实际 active degree 而非原图 degree 分配。

## 8. Multi-GPU 与分布式 GPU fixed-point

MNMGDatalog 是本语料中唯一同时直接覆盖递归 query、multi-GPU 和 multi-node 的论文：Polaris 每节点 4×A100/NVLink，跨节点 Slingshot 11，CUDA-aware MPI 可绕过 host staging；它分别测单轮 join+materialization+all-to-all 与完整递归应用，并对 1–32 GPU 给出 strong/weak scaling [4]。这比早期 multi-GPU BFS 更接近 RPQ，因为通信对象是 tuples/delta 而非仅 frontier vertices。

不过 BFS 文献揭示一个必须保留的反例：direction-optimized BFS 的 compute-to-communication ratio 极低，多 GPU 扩展尤其困难；高/低 degree 顶点需要不同通信策略，且 iteration-boundary-only communication 不够灵活 [16]。因此 multi-GPU RPQ 不能只以边均分：应按 `(label,state)` 的活跃流量、跨分区 transition cut 和 delta skew 共同划分。CRPQ 还需把 atom endpoint relations 依 join key 重分区，通信量可能超过遍历本身。

## 9. 可迁移机制表

| 机制 | 来源 | 迁移到 RPQ | 迁移到 CRPQ | 证据 |
|---|---|---|---|---|
| `full/delta/new` 半朴素 fixed-point | GPUJoin, GPUlog | 将 tuple 扩展为 `(u,v,q)` 或 `(v,q)` | 每个 path atom 生成 endpoint relation | 直接证据 |
| HISA / sorted range index | GPUlog | 按 `(state,label,key)` 做范围探测 | 为 WCOJ 提供有序 domain | 直接证据 |
| columnar relation | VFLog | 只读取当前 transition 需要的列 | endpoint relation 按变量列操作 | 直接证据 |
| frontier advance/filter + visited | Gunrock, Enterprise | product-graph traversal | 产生 atom 候选并早过滤 | 强邻近 |
| Boolean semiring + complement mask | GraphBLAST | label matrix × state frontier | masked SpGEMM/交集组合 atoms | 强邻近 |
| WCOJ / set intersection | GPU LFTJ, cuMatch | 非核心；可合并批量 endpoint queries | 共享变量与环形合取的主机制 | 强邻近 |
| chunk allocation + double-buffered result drain | INFINEL | 流式输出 all-pairs endpoints/witnesses | 防止 binding table 超过 VRAM | 强邻近 |
| SSD partition scheduling + host/GPU dynamic buffers | GFlux | out-of-core product traversal | trillion-edge multi-hop pattern 的存储执行骨架 | 强邻近 |
| active SubCSR / partition compaction | Subway, Scaph | 只搬当前 label/state 所需邻接 | 分批生成 atom relations | 弱邻近 |
| filter/compaction/zero-copy 动态选择 | HyTGraph | 随 frontier 密度切换 | 随各 atom 中间关系密度切换 | 弱邻近 |
| CUDA-aware all-to-all + local materialization | MNMGDatalog | owner-based distributed delta | 依 shared-variable key repartition | 直接证据（RPQ）；研究设想（CRPQ） |
| degree-aware CPU/GPU partition | TOTEM | CPU 处理低并行/大状态分区 | CPU 接管高分歧或超显存 atom | 弱邻近 |
| dynamic edge insertion / anti-section | ATC/Hornet | 批量插入新 product reachability edges | 可维护重复查询的 atom closure | 直接证据（TC）；研究设想（labeled RPQ） |

## 10. 核心 evidence matrix

“端到端”指论文是否明确把装载、预处理、CPU–GPU 传输和结果物化纳入主时间；不能从未报告推定包含。

| 工作 | 任务/机制 | 硬件 | 数据集与 baseline | 计时、OOM/timeout、代码 | RPQ/CRPQ 判定 |
|---|---|---|---|---|---|
| GPUJoin [1] | TC；iterated hash join、fusion、sort/unique | 1×A100；ThetaGPU 节点双 EPYC 7742、128 cores；CUDA 11.4 | 19 个 SNAP/SuiteSparse/road 图；Soufflé 2.3（128 threads）、cuDF | 至少 10 次均值；表报 CUDA/cuDF OOM；pinned 比 UM 快 2.6–4.1×，但 pinned 在 Gnutella31 OOM；代码/数据/文档公开；无 timeout 口径 | **直接证据** |
| GPUlog [2] | 通用 Datalog；HISA、temporal materialization、eager buffers | H100 80GB + EPYC 7713；另测 A100、MI250、MI50 | REACH、SG、CSPA；Soufflé、GPUJoin、cuDF | 明确报 GPUJoin/cuDF OOM；REACH 最大 closure 1.91B tuples；merge 约 42%、join 约 39%（CSPA）；公开 GPUJoin 来源，GPUlog artifact 可用；输入搬运是否计入主表未清楚 | **直接证据** |
| VFLog [3] | column-oriented GPU Datalog fixed-point | H100（论文亦做 CPU column engines） | SG、KRR/OWL 等；VLog、Nemo、GPUlog/FVLog variants | 主张对 CPU column engines >200×、对 GPU Datalog 约 2.5×；承认 uncompressed/surrogate columns 增显存；代码仓库公开；OOM/timeout 与传输口径未统一报告 | **直接证据** |
| MNMGDatalog [4] | multi-node multi-GPU Datalog；all-to-all、recursive aggregation | Polaris：每节点 EPYC 7543P 32-core、512GB、4×A100/NVLink；Slingshot 11 | TC/SG/WCC/CSPA 等；单 GPU 比 GPUlog/GPUJoin/cuDF，多节点比 SLOG | 拆测单轮 join、materialization、all-to-all 与完整应用；CUDA-aware MPI 与 host-buffer MPI 对照；1–32 GPUs；无统一 OOM/timeout 表；论文公开，代码可用性未在正文核心段明确 | **直接证据** |
| Anti-Section TC [5] | sparse TC；anti-section + Hornet dynamic insertion | NVIDIA Titan V | 对 NetworkX、SEI-GBTL、SuiteSparse、cuSPARSE | 官方摘要确认显存 footprint 动机与 baseline；预处理/传输/OOM/timeout/代码在可访问元数据中未报告 | **直接证据**，但复现实验信息较弱 |
| Gunrock [6] | frontier BFS/SSSP/CC/TC；advance/filter/intersection | K40c 12GB；双 Xeon E5-2637v2、256GB | 9 个 scale-free/mesh 图；Boost、PowerGraph、Ligra、Galois、CuSha、MapGraph、hardwired GPU 等 | **明确排除 disk→RAM 与 CPU→GPU transfer**；10 次均值；表中报 MapGraph 等 OOM；无需图预处理；开源 | **强邻近** |
| Enterprise [7] | direction-optimized BFS；无重复 frontier、degree scheduling、hub cache | 论文主实验 GPU 型号需原文表核验 | Graph500/真实图；与 GPU BFS baselines | 官方论文可访问；本调查未抽取统一端到端/传输/OOM/代码口径 | **强邻近** |
| GraphBLAST [8] | masked SpMV/SpMSpV/SpGEMM；push/pull；visited mask | K40c 12GB；双 E5-2637v2、528GB；另析 Titan V | 9+ 图；SuiteSparse GraphBLAS、Ligra、Gunrock、Enterprise 等 | **明确排除 disk→RAM 与 CPU→GPU transfer**；10 次均值；版本/commit 详列；mask-first 避免 SpGEMM OOM；开源 | **强邻近** |
| GPU LFTJ/AMHJ [9] | GPU WCOJ 与 adaptive multipredicate join | 原文实验硬件本调查未完整抽取 | relational data 与 graph clique；pairwise hash join、先前 GPU LFTJ | 报告 AMHJ 至多 14.4× 对 cascade pairwise join、ALFTJ 至多 67× 对先前 GPU LFTJ；预处理/传输/OOM/代码未核验 | **强邻近**，数值仅作机制背景 |
| cuMatch [10] | complex subgraph query 的单次 multi-way WCOJ；partition/scheduling/fusion | 原文硬件表未从官方页面抽取 | complex patterns；对 SOTA CPU/GPU methods | 官方摘要称 orders-of-magnitude 且无 OOM；timeout、预处理/传输、代码未核验，不引用细分 speedup | **强邻近** |
| G2Miner [11] | GPU pattern mining；on-demand exploration、multi-GPU scheduling | 1–8×V100；CPU baseline 为 56 cores | 多 graph/pattern；Pangolin、PBE、Peregrine、GraphZero | V100 上 5.4×/7.2× 对 GPU baselines，48.3×/15.2× 对 CPU baselines；1–8 GPU 近线性；USENIX 论文/材料公开；不含 RPQ closure 物化 | **强邻近** |
| Subway [12] | out-of-GPU-memory active SubCSR + local async convergence | Titan XP 12GB；Xeon Phi 7210 64 cores、128GB；CUDA 9 | 6 图，最高 RMAT 10B edges/81GB；BFS/CC/SSSP/SSWP/SSNSP/PR；PT、optimized PT、UM | 只报确实超 12GB 的 cases；SubCSR generation+transfer 有分解；相对 optimized PT 4.3×、UM 5.7× 平均；开源；无 timeout | **弱邻近** |
| Scaph [13] | value-driven differential scheduling | P100 16GB；双 Xeon E5-2680v4 28 cores、512GB；PCIe 3.0×16 | 6 real + RMAT；CC/SSSP/MST/NNDR/GCS；Totem、Graphie、Garaph | 表报 abnormal termination 为 N/A；传输量与迭代数有案例分解；执行时间是否包含一次性图 partition 未明确；代码情况未核验 | **弱邻近** |
| HyTGraph [14] | 每分区选择 filter/compaction/zero-copy；streams overlap | 主平台和 GTX1080/P100/2080Ti sensitivity | 5 real graphs；PR/SSSP/CC/BFS；Grus、Subway、EMOGI、Galois | SSSP 分析明确剔除 preprocessing；报告 transfer volume 与 ablation；最高 10.27×；OOM/timeout/代码未统一报告 | **弱邻近** |
| INFINEL [17] | unpredictable large-output graph query；CAT、segmentation、double buffering | 双 16-core 3.0GHz CPU、A100 80GB、1TB RAM、6.4TB PCIe SSD | triangle listing；RMAT24–27、LiveJournal、Orkut、Friendster、Twitter；conventional two-phase methods | 官方摘要的“最高 31.5×”仅限 triangle listing ULO 对 two-phase；artifact 可复现大部分实验；固定 16GB output buffer 时输出 142.5GB–2.0TB，INFINEL-SD 12–170s；可切 kernel-only/完整输出；无 timeout 口径 | **强邻近**：输出管线，不是 RPQ kernel |
| GFlux [18] | SSD+GPU out-of-memory multi-hop pattern；partition scheduling、dynamic buffers | 可访问官方元数据未报告 | trillion-edge graph；称与 SOTA 对比，但名称/数据未从原文核验 | IEEE/KAIST 元数据核验；代码、OOM、timeout、预处理/传输分解未核验；不引用 speedup | **强邻近**：语义接近，实验细节证据受限 |

## 11. 批评性综合

第一，**直接证据支持“递归关系代数能在 GPU 上高效执行”，但尚未支持“任意 RPQ/CRPQ 已解决”**。GPUJoin/GPUlog 的 TC 没有 automaton state 与多 label，SG/CSPA 虽证明 n-way body，却不是 CRPQ 的 path-atom workload。迁移需要同时测 automaton size、label selectivity、source binding、endpoint output size 和 query shape。

第二，frontier 与 relational delta 本质相近，却有不同的物化边界。Gunrock/GraphBLAST 只保留 active states 和 visited mask，更适合 single-source existential RPQ；GPUlog 类系统物化 endpoint tuples，更适合 all-pairs RPQ 和后续 CRPQ join。把前者在 BFS 上的 TEPS 与后者在 closure 上的 seconds 横向排名没有意义，必须固定输出语义。

第三，性能证据受计时口径强烈影响。Gunrock 与 GraphBLAST 明确排除磁盘装载和 CPU–GPU 传输；HyTGraph 的一项分析剔除 preprocessing；Subway 的价值恰恰来自把 subgraph generation 与 transfer 纳入。若 RPQ 需要为每个 label 建 CSR/CSC、为 automaton 建 product index，这些成本可能超过短查询 kernel，必须同时报告 cold、warm 与 amortized 三种口径。

第四，OOM 是语义问题而不只是工程问题。TC 输出可达对本身可能为 `Θ(|V|²)`；CRPQ 中 endpoint relations 和 partial bindings 还会进一步放大。GPUlog 的 1.91B tuple closure 与 cuMatch 的 memory-efficient WCOJ 表明“避免无用中间结果”比单纯更快的 kernel 更关键。Unified Memory 能避免部分 OOM，但 GPUJoin 实验显示 pinned memory 快 2.6–4.1×，UM 的可扩容与性能存在直接冲突。

第五，multi-GPU 证据应以 communication-normalized 指标解释。G2Miner 的 1–8 GPU 线性 scaling 来自 pattern mining 的任务切分，不能覆盖 RPQ 的每轮全局 delta；MNMGDatalog 更有说服力，因为它显式包含 all-to-all materialization。即便如此，BFS 研究提醒 direction-optimized traversal 的计算/通信比过低，更多 GPU 可能只增加同步和去重。

第六，复现性不均衡。Gunrock、GraphBLAST、Subway、GPUJoin、VFLog 有公开实现或明确仓库；GPUlog 论文明确依赖可获取 GPUJoin code，并提供 artifact。Anti-Section TC、cuMatch、Scaph/HyTGraph 的核心算法可核验，但本次可访问材料不足以统一确认代码、timeout 和端到端计时；这些缺口已在 evidence matrix 标出，不应用摘要中的最大 speedup 支撑系统级结论。

## 12. 研究设想与优先实验

1. **统一 product-delta IR。** 以 `(binding-id, vertex, automaton-state)` 作为 frontier/delta；同一 IR 可选择 Gunrock-style advance 或 GPUlog-style range join。先做 existential single-source RPQ，再做 all-pairs materialization。
2. **label/state-aware push–pull。** 估算当前可用 transition 的 active edges、未访问 product states 与 transpose-index footprint，而非仅看 vertex frontier。对每个 NFA strongly connected component 独立选择方向。
3. **递归内早合取。** CRPQ 不必等每个 RPQ atom 完全物化；把已绑定 shared variables 转成 mask，像 GraphBLAST mask-first 与 cuMatch WCOJ 一样剪枝。需要证明不会因过早过滤破坏 monotone fixed-point。
4. **显存策略三分法。** dense active partitions 用 bulk copy，稀疏连续区域用 compaction，稀疏离散区域用 zero-copy；决策特征加入 label selectivity 与 automaton transition density。
5. **分布式两级去重。** GPU 内先 sort/unique 或 bitmap，跨 GPU 再按 owner 做 all-to-all；高频 `(vertex,state)` 用 replicated bitmask，低频 tuple 点对点交换。该设想结合 MNMGDatalog 与 multi-GPU DOBFS，但尚无 CRPQ 验证。
6. **强制完整测量。** 至少报告 graph parsing、label-index construction、automaton compilation、host→device、kernel、每轮 allocation/dedup、intermediate/output materialization、device→host；统一 OOM 和 timeout（例如 1 h）并保留失败样本。

建议基准矩阵覆盖：低/高直径、scale-free/road、低/高 label entropy；chain/star/cycle CRPQ；Kleene star、alternation、inverse edge；bound-source 与 all-pairs；输出从稀疏到近二次；单 GPU 16/24/80GB、PCIe 与 NVLink、多 GPU 单节点和多节点。Baselines 至少包括 CPU RPQ/CRPQ engine、Soufflé/RecStep、GPUlog 或 VFLog、Gunrock/GraphBLAST，以及 cuMatch/WCOJ 路线。所有系统须使用相同预处理资产或分别报告 amortization break-even。

## 13. 对研究问题的回答

**RQ1。** 最可迁移的核心是半朴素 `delta` fixed-point、frontier/visited mask、label-aware adjacency、sorted range index 与 WCOJ。单源 RPQ 优先 frontier/product graph；all-pairs RPQ 优先 recursive RA；CRPQ 需要两者之后的 WCOJ，或在递归中以共享变量 mask 早剪枝。

**RQ2。** 可信的性能比较必须限定硬件与口径。直接递归证据主要来自 A100/H100 数据中心 GPU；经典遍历来自 K40c/Titan XP/P100。前者能处理数亿到十亿 closure tuples，后者能处理十亿到百亿 edge graph，但任务输出语义不同。多篇经典图框架排除传输，out-of-core 系统则专门计量传输，因此最大 speedup 不可混用。OOM 被多篇论文报告，timeout 却普遍缺失。

**RQ3。** 最大空白是完整的 GPU RPQ/CRPQ query engine：它应同时支持 automaton semantics、source/target bindings、多个 path atoms、共享变量、端点/路径结果语义、out-of-core 与 multi-GPU，并以冷/热端到端口径复现。当前研究只分别解决这些组件。

## 参考文献

[1] Ahmedur Rahman Shovon, Thomas Gilray, Kristopher Micinski, Sidharth Kumar, “Towards Iterative Relational Algebra on the GPU,” USENIX ATC, 2023.

[2] Yihao Sun, Ahmedur Rahman Shovon, Thomas Gilray, Sidharth Kumar, Kristopher K. Micinski, “Optimizing Datalog for the GPU,” ASPLOS, 2025.

[3] Yihao Sun, Sidharth Kumar, Thomas Gilray, Kristopher K. Micinski, “Column-Oriented Datalog on the GPU,” AAAI, 2025.

[4] Ahmedur Rahman Shovon, Yihao Sun, Kristopher K. Micinski, Thomas Gilray, Sidharth Kumar, “Multi-Node Multi-GPU Datalog,” ICS, 2025.

[5] Oded Green, Zhihui Du, Sanyamee Patel, Zehui Xie, Hang Liu, David A. Bader, “Anti-Section Transitive Closure,” HiPC, 2021.

[6] Yangzihao Wang, Yuechao Pan, Andrew Davidson, et al., “Gunrock: GPU Graph Analytics,” ACM Transactions on Parallel Computing, 2017.

[7] Hang Liu, H. Howie Huang, Yang Hu, “Enterprise: Breadth-First Graph Traversal on GPUs,” SC, 2015.

[8] Carl Yang, Aydın Buluç, John D. Owens, “GraphBLAST: A High-Performance Linear Algebra-based Graph Framework on the GPU,” ACM Transactions on Mathematical Software, 2022.

[9] Haicheng Wu, Daniel Zinn, Molham Aref, Sudhakar Yalamanchili, “Multipredicate Join Algorithms for Accelerating Relational Graph Processing on GPUs,” ADMS, 2014.

[10] Sungwoo Park, Seyeon Oh, Min-Soo Kim, “cuMatch: A GPU-based Memory-Efficient Worst-case Optimal Join Processing Method for Subgraph Queries with Complex Patterns,” Proceedings of the ACM on Management of Data, 2025.

[11] Xuhao Chen, Arvind, “Efficient and Scalable Graph Pattern Mining on GPUs,” OSDI, 2022.

[12] Amir Hossein Nodehi Sabet, Zhijia Zhao, Rajiv Gupta, “Subway: Minimizing Data Transfer during Out-of-GPU-Memory Graph Processing,” EuroSys, 2020.

[13] Shuai Zheng, Changyou Zhang, et al., “Scaph: Scalable GPU-Accelerated Graph Processing with Value-Driven Differential Scheduling,” USENIX ATC, 2020.

[14] Qiange Wang, Xin Ai, Yanfeng Zhang, Jing Chen, Ge Yu, “HyTGraph: GPU-Accelerated Graph Processing with Hybrid Transfer Management,” IEEE ICDE, 2023.

[15] Abdullah Gharaibeh, Lauro Beltrão Costa, Elizeu Santos-Neto, Matei Ripeanu, “Efficient Large-Scale Graph Processing on Hybrid CPU and GPU Systems,” ACM Transactions on Computer Systems, 2014.

[16] Yuechao Pan, Yangzihao Wang, Yuduo Wu, Carl Yang, John D. Owens, “Multi-GPU Graph Analytics,” SC Technical Poster, 2015.

[17] Sungwoo Park, Seyeon Oh, Min-Soo Kim, “INFINEL: An Efficient GPU-Based Processing Method for Unpredictable Large Output Graph Queries,” PPoPP, 2024.

[18] Seyeon Oh, Heeyong Yoon, Donghyoung Han, Min-Soo Kim, “GFlux: A Fast GPU-Based Out-of-Memory Multi-Hop Query Processing Framework for Trillion-Edge Graphs,” IEEE ICDE, 2025.

## 附：核验限制

本笔记以可访问论文原文与官方学术页面为主。Enterprise、GPU LFTJ/AMHJ、cuMatch、GFlux 和 Anti-Section TC 的部分实验细节未能从当前可访问文本完整抽取，因此未用其细分数字形成核心性能排序。WGLog（2026）虽与递归 GPU query 高度相关，但检索时仅为最新 arXiv 预印本且超出建立稳定比较所需的复现周期，故未进入核心 16 篇，只作为后续更新候选。
