# Learned Query Optimization、LLM for Graph Databases 与批评方法学：证据地图

## 摘要

本报告回答三个问题：RQ1，learned 方法在图查询生命周期哪些环节已经显示端到端执行收益，而不只是预测精度；RQ2，LLM 在 Cypher/GQL/SPARQL 上的证据是否已从“能生成可执行查询”跨越到“能优化查询执行”；RQ3，哪些方向适合作为可复现、可证伪的硕士课题。检索得到的核心判断是：**图数据库中的 learned evidence 很不均衡**。BGP/星形/链形 conjunctive queries 的 cardinality estimation 已有 LMKG、GNCE 等直接工作，但它们主要报告 q-error 与 estimator latency，通常没有把估计器接入优化器后测量 workload runtime；SPARQL join ordering 和图查询算法选择有少量端到端证据，但早期结果显示 planning overhead 可能吞没 execution gain。对完整 RPQ（尤其 Kleene closure）和 CRPQ，本次检索没有发现经过核验的 learned cardinality/cost/plan optimizer 直接证据；现有强基线是 Waveguide、Nguyen 等的显式 cost model，以及 Pang 等的 Monte Carlo cardinality + materialized-view planning。SUBLIME 证明“按 query/data features 选择图算法”有价值，但任务是 subgraph matching，并非 RPQ/CRPQ。

LLM 侧的 Text-to-Cypher/SPARQL 已快速成熟为执行准确率问题，但 **execution accuracy 不是 execution performance**。CypherBench 中最强闭源模型的查询可执行率很高而答案执行准确率只有约六成，说明语法成功远不等于语义正确；Text2Cypher、Auto-Cypher 等多以 BLEU/Exact Match 或结果等价为终点，没有证明计划更快。真正测量性能的 LLM 工作主要来自 relational SQL：LLM-QO、GPTuner、R-Bot/LITHE；它们对图查询优化属于强邻近证据，不能直接外推。最终建议优先做“轻量模型/规则护栏 + 图引擎真实执行反馈”的窄课题，而不是让通用 LLM 进入每次在线 plan decision 的关键路径。

## 1. 研究问题与范围

- **RQ1**：learned cardinality/cost/plan selection/scheduling/partitioning 在 RDF、property graph、SPARQL、Cypher、RPQ/CRPQ 中是否改善了真实执行时间、吞吐或资源，而不只是 q-error？
- **RQ2**：LLM 的 Text-to-Cypher/GQL/SPARQL、rewriting、plan suggestion、log analysis 和 DB agent 是否具备可执行、正确、低成本且可重复的端到端证据？
- **RQ3**：面对 workload drift、跨图迁移、训练/推理成本和 correctness 风险，哪些小课题能以强规则/传统 cost baseline 被公平检验？

这里将“图查询”区分为：（a）RDF BGP/普通 conjunctive graph pattern；（b）property-graph pattern/Cypher；（c）RPQ/SPARQL property paths，包含正则连接与 Kleene closure；（d）CRPQ，即多个 RPQ atom 的 conjunction。不能因为某工作支持普通 chain query，就称其支持 RPQ；固定长度 chain 与任意长度 closure 在表示、估计和执行上是不同问题。

证据标签：

- **直接证据**：目标查询类/图系统中，测量 estimator、planner 或执行器的真实效果；若只测 q-error，会额外注明“组件级”。
- **强邻近**：机制和决策点相同，但数据库模型或查询类不同，例如 relational join ordering 对 SPARQL BGP。
- **弱邻近**：只证明生成/表示/诊断可行，或只给 proxy metric。
- **研究设想**：由空白推导出的待检验命题，不描述为已有结果。

## 2. 方法：宽搜、窄搜与反证

检索时间截至 2026-09-07。宽搜覆盖 ACM DL/PACMMOD、PVLDB、ACL Anthology、AAAI/ICAPS、EDBT OpenProceedings、Springer/期刊页面、arXiv 与作者/项目仓库；关键词分为五组：`learned cardinality + RDF/KG/property graph/SPARQL`，`RPQ/CRPQ + cardinality/cost/optimizer`，`learned join ordering/plan selection + graph/SPARQL`，`Text-to-Cypher/GQL/SPARQL + execution accuracy`，以及 `LLM + query optimization/rewriting/tuning/diagnosis`。窄搜进一步检查每篇论文的实验节、表格、训练/推理时间、baseline 与代码/数据声明；无法从原论文、官方会议页或作者仓库确认的工作不作为核心证据。

反向检索特别寻找：（1）q-error 改善但计划未改善；（2）planning/inference overhead 大于 execution saving；（3）workload/schema/data drift；（4）Text-to-query 的语法可执行但答案错误；（5）LLM rewrite 不等价或 agent remediation 不安全。直接 RPQ/CRPQ learned evidence 还以 `regular path`, `property path`, `Kleene closure`, `finite automata plan`, `learned`, `neural`, `reinforcement learning` 交叉检索。结论是“**本次检索未发现**”，不是数学意义上的不存在证明。

## 3. 生命周期分层与证据密度

| 生命周期层 | 已有 learned/LLM 方法 | 图查询直接证据 | 端到端证据密度 | 主要风险 |
|---|---|---:|---:|---|
| 自然语言到查询 | Text2Cypher、CypherBench、Auto-Cypher、NL-to-SPARQL agents | 多 | 中：多测结果执行准确率，几乎不测更快计划 | schema grounding、语义错误、泄漏、模型漂移 |
| 逻辑改写 | LLM rewrite（主要 SQL） | 未检到可信 Cypher/RPQ optimizer 直接证据 | 低 | 等价性不可保证，验证成本 |
| Cardinality/selectivity | LMKG、GNCE、HRQE/FICE | BGP/固定图形有；RPQ/CRPQ 未检到 | 低到中：以 q-error 为主 | 训练成本、更新、q-error 与 plan regret 脱节 |
| Cost/runtime prediction | learned cost models、zero-shot cost models | 图 RPQ 主要仍是解析式/采样 cost model | 低 | 硬件/配置迁移、tail error |
| Join/plan/算法选择 | L2P-STAR、SPARQL RL、ReJOOSp、SUBLIME | 有但查询类分散 | 中 | planner overhead、训练分布、候选空间受限 |
| 资源调度 | Decima、WiSeDB/LSched（非图专用） | 未检到图查询专用 | 强邻近 | 长任务适合，短查询决策开销难摊销 |
| 硬件/引擎路由 | zero-shot cost model、cross-engine selection | 未检到 RPQ/CRPQ 专用 learned work | 强邻近 | hardware descriptor 不充分、重训 |
| 物化/分区 | NeuroShard/Grep（关系型）；WISE/MMC/WawPart（图、非 learned 或聚类） | 图 workload-aware 有，learned 很弱 | 中（传统）/低（learned） | 重分区成本、workload drift |
| 运行日志/诊断 | D-Bot、DBA-Bench | DBMS 直接，但非图专用 | 中；生产安全证据偏负面 | 多步延迟、误操作、因果链截断 |

横向看，越接近在线毫秒级决策，传统统计、采样、规则和小模型越占优；LLM 更适合离线知识提取、候选生成和低频 DBA workflow，并由确定性验证器把关。

## 4. Evidence matrix：图查询 learned methods

### 4.1 Cardinality/selectivity 与 cost

| 工作 | 查询类与方法 | 证据与位置 | 是否证明执行更快 | 成本、迁移、基线 | 代码/数据 | 分级 |
|---|---|---|---|---|---|---|
| Davitkova et al., **LMKG** (EDBT 2022) | RDF KG 上 star、chain；复杂 tree/snowflake 由分解处理；supervised DNN 与 autoregressive model | 原文 §8、Fig. 4：LMKG-S 每 epoch 约 SWDF 13s、LUBM 16s、YAGO 48s，通常 100/200 epochs；LMKG-U 每 epoch 约 10/4/20 min，通常 5/10 epochs，较大样本可到 36 min/epoch。报告 q-error、estimation time、space | **否**。论文的“execution time”是 estimator 执行时间，不是将其接入 triplestore 后的 workload runtime | 对 G-CARE 方法、SUMRDF、WanderJoin、NeuroCard、MSCN；transductive，需面向 graph/workload 采样 | [作者项目含代码](https://dbis.cs.rptu.de/publications/2022/confedbtDavitkovaG022.html)；实验数据为 SWDF/LUBM/YAGO | **直接证据（组件级）** |
| Schwabe & Acosta, **GNCE** (SIGMOD/PACMMOD 2024) | KG embedding + directed-query GNN，估计 conjunctive query cardinality | 原文实验比较 sampling、summary、learned CE；报告 q-error、estimator latency、参数量，并测试 unseen entities | **否**；摘要只说有改善 query optimization 的潜力 | 相比 LMKG 等更小、更快；仍需 graph embeddings，对 unseen graph 的迁移不是该文已证实能力 | 论文可核验；公开代码状态在本次检索中未从官方页确认 | **直接证据（组件级）** |
| Teng et al., **HRQE** (2024) | qualifier-aware GNN，hyper-relational KG cardinality | 原文 Table 4/5 附近报告 mean q-error、inference 与 training time；三 HKG（WD50K、WikiPeople、JF17K） | **否**，未见 optimizer integration | 对 GNCE/GNCE+Qual、sampling/summary；训练约数百秒、推理毫秒级（依数据集），但 query split 6:4 且任务专门化 | querysets 是论文贡献；代码状态未确认 | **直接证据（组件级）** |
| Schwabe et al., **FICE** (ISWC 2026, arXiv 2607.28311) | factor-graph encoder + query decoder，跨 graph fully inductive BGP CE | 摘要：10 KGs，整体 median q-error 由最佳 competitor 13.54 降到 5.34，decoder inference <1 ms | **否**；截至检索时仍以 CE metric 为主 | 直接针对 LMKG/GNCE 的跨图重训问题；offline encoder 仍需在目标 KG 生成 embedding | 2026 新作，独立复现尚少 | **直接证据（组件级，近期）** |
| Yakovets et al., **Waveguide** (EDBT 2015/后续论文) | SPARQL 1.1 property paths/RPQ，WFA/waveplan 显式 cost-based optimization | 原文实验节：同一 property-path query 的 plan 可相差 orders of magnitude；与主流 engines 比较 query runtime | **是**，但不是 learned | 强 baseline：有限自动机 plan、path views、显式 cost；需要统计与 plan enumeration | 原型论文公开；老系统复现风险较高 | **直接证据（非学习 RPQ baseline）** |
| Nguyen et al. (Journal of Heuristics 2022) | RPQ unit-subquery cost model，支持分解/批处理决策 | 摘要与实验：Alibaba/YAGO/Freebase + synthetic，cost-estimation accuracy 约 87%，优于 automata/rare-label 方法 | 部分：报告由 cost-based decomposition 带来的性能比较，但不是 learned | 重要强规则 baseline；对 query/data 细粒度统计，迁移无需神经训练 | 代码未确认 | **直接证据（非学习 RPQ baseline）** |
| Pang et al. (PACMMOD 2024) | full RPQ（含 Kleene closure）的 AODC plan、Monte Carlo cardinality、物化视图选择 | 原文 Abstract、§7.2、实验：Wikidata Query Logs 上总处理时间相对 ad-hoc 9.73× speedup；说明 exact pair-label synopsis 在 Wikidata 构建超过 2h，故采用 sampling | **是**，端到端 workload runtime；收益包含物化视图，不可归因于 CE 单项 | baseline 是 ad-hoc 与已有 RPQ estimation；有 memory budget，需计入 view build/storage | 数据为 Wikidata query logs；代码状态未确认 | **直接证据（非学习、最强 RPQ baseline）** |

**RPQ/CRPQ 核验结论。** LMKG 所说的 chain query 是固定数量 triple patterns，不含 regular expression 或 Kleene closure；GNCE/FICE 处理 BGP/conjunctive queries，也不能据此声称支持 CRPQ。Waveguide、Nguyen 和 Pang 直接支持 RPQ，但均不是 learned estimator。Pang 支持 full RPQ 与 closure，仍不是 CRPQ 的 learned CE。**截至本次检索，未发现经过原始论文核验的 learned cardinality/selectivity model 直接面向 full RPQ 或 CRPQ，更未发现把此类 learned estimator 接入 RPQ/CRPQ optimizer 后证明端到端加速的工作。** 这是最清晰的研究空白，但也意味着新工作必须先击败很强的解析式/采样 baseline。

### 4.2 Join、plan 与算法选择

| 工作 | 决策点 | 真实结果 | 成本与反例 | 可迁移性/资源 | 分级 |
|---|---|---|---|---|---|
| Namaki et al., **L2P-STAR** (ICAPS 2017) | 用 XGBoost imitation/DAgger 学 STAR 的 fetch/selection policy | 原文 Table 2：YAGO/DBpedia/Freebase 上约 3.7×/5×/47.7× 相对 STAR，accuracy 约 94%/97%/96%；测量从接收查询到 top-k answer 的 CPU time | oracle beam search 生成 labels 昂贵；任务是 approximate top-k graph reasoning，不是 declarative exact RPQ/CRPQ | Table 5 有跨 KG transfer，但准确率下降；20 templates、2K generated queries，50/20/30 split；代码/数据链接见论文 | **直接证据，但弱对应 RPQ** |
| Eschauzier et al., SPARQL RL join optimizer (ESWC 2023 poster) | Tree-LSTM/value-guided join ordering，Comunica + WatDiv 100K triples | 原文 Table 1：部分模板 execution 更快，但 **RL planning 为 0.02–1.0s，Comunica planning 多为 0.001–0.017s**；许多模板 RL execution 也更慢。例如 C1 总时约 3.62s 对 0.083s | 作者明确称 preliminary，只优化 BGP；声称大图可能 amortize 尚未实证 | 18 templates，小数据，外推风险高 | **直接证据（负面/初步）** |
| **ReJOOSp** (BDCC 2024) | 集成 Luposdate3000 的 RL SPARQL join order optimizer | 论文以 join-tree quality/执行指标比较 GraphDB/Jena/Luposdate；显示对训练 query size 邻域（约 n±3）较好 | 模型按 query size 专门化，复杂 SPARQL operator 未覆盖；训练时间与 workload dependence 是限制 | 代码可从作者生态追溯但本次未确认稳定 artifact | **直接证据（有限）** |
| Kuraya et al., **SUBLIME** (PACMMOD/SIGMOD 2026) | 基于 query/data handcrafted features 选择 subgraph matching algorithm | 摘要：相对 rule-based baselines，embeddings/s 最多 +36.0%，coverage 最多 +46.3% | 是 algorithm selection，不是 cardinality；收益是 oracle portfolio 内选择，受候选算法覆盖制约 | 跨同分布 graph 的泛化是目标；训练数据为各算法性能观测 | **强邻近**：最接近“为每个 graph query 选算法” |
| Marcus et al., **Neo** (PVLDB 2019)；Marcus et al., **Bao** (SIGMOD 2021)；Yang et al., **Balsa** (SIGMOD 2022)；Zhu et al., **Lero** (PVLDB 2023) | relational join/physical plan learning、hint/plan ranking | 这些论文在 JOB/TPC-H 类 workload 报告真实 runtime；Bao/Lero 用 native optimizer 生成候选，风险较低 | Lero §实验报告：Neo/Balsa 训练 72h 后，除原 JOB 外仍未匹配 PostgreSQL；说明复现与 generalization 远弱于 headline | 需要 workload executions；非图查询，不能直接外推 | **强邻近** |
| Zhang et al., simple adaptive **LIP+AJA** (PVLDB 2023) | 无训练的 runtime bloom/semi-join + adaptive join | 摘要与 §6：常与 Bao/Balsa 竞争或更好；TPC-H-Complex 上 LIP 约 1.4×；还能改善 learned plans | 无昂贵训练；也有 bloom/hash overhead，但测得较小 | 跨 query construct 更稳健，是 learned optimizer 必须包含的 baseline | **强反证/强 baseline** |

### 4.3 Scheduling、hardware-aware autotuning 与 partitioning

图专用证据很少，需明确从相邻领域迁移时的边界。

| 工作/方法族 | 已证实内容 | 与图查询的关系 | 不足与应设 baseline | 分级 |
|---|---|---|---|---|
| Mao et al., **Decima** (SIGCOMM 2019) | 25-node Spark cluster，平均 job completion time 至少改善 21%，高负载期最多 2×；有代码 | 可把 distributed graph query 的 operator DAG 视为 job DAG | 面向秒/分钟级 dataflow job，不能证明毫秒级 query scheduling 能覆盖 GNN/RL inference | **强邻近** |
| Marcus & Papaemmanouil, **WiSeDB** (PVLDB 2016) | 学习 workload management decision tree，联合 provisioning、placement、scheduling | 证明 workload-level learned policy 可落地 | 假定 latency predictor 可靠；非图查询，需以 FIFO/SJF/cost-aware scheduling 为 baseline | **强邻近** |
| Negi et al., SCOPE learned optimizer steering (SIGMOD Industry 2021) | 150K daily production jobs，rule configuration 带来平均 7–30% runtime saving，部分最多 90% | “学习选择 optimizer rule signature”可迁移到 graph engine optimizer knobs | 大量重复生产 workload；小型公开图 benchmark 不具同等训练信号 | **强邻近（生产）** |
| Hilprecht & Binnig et al., **Zero-Shot Cost Models** (PVLDB 2022) | 在未见 database 上 cost prediction，无需每库执行大训练集 | graph plan/tree encoder 与硬件描述可借鉴 | 主要是 prediction；硬件/配置更换后的 plan quality 仍须端到端验证 | **强邻近** |
| Negi et al., learned big-data cost model (VLDB 2020) | learned cost 比原模型准确 2–3 orders、与 runtime correlation 高 20×；70% plan changes 带来 latency/resource 改善 | 可迁移到分布式 graph operator cost | 生产 SCOPE 特征与图 engine 不同；仍依赖 optimizer candidate space | **强邻近** |
| Van Aken et al., **OtterTune** (SIGMOD 2017)、Li et al., **QTune** (PVLDB 2019) | learned/DRL DB knob tuning，优化吞吐/延迟 | 可用于 Neo4j/GraphDB knobs，但未见图引擎直接评测 | offline/低频适合；baseline 应含 vendor default、random、SMAC/BO | **强邻近** |
| WISE (2020)、WawPart (2022)、MMC (VLDBJ 2024)、Pang (2024) | workload-aware RDF/KG partition/replication/materialization 可减少跨分区 join 或 workload time | **图直接**，但主要是 sketch、clustering、greedy、sampling，不是 learned neural policy | learned partitioner 必须至少击败这些低成本方法，并把 migration、replication、storage 计入 amortized cost | **直接非学习 baseline** |
| **NeuroShard**、Grep | 从 query/workload graph 学 multi-objective sharding 或 partition keys | 机制可迁移 | 关系数据库 transaction/sharding；没有 RPQ/CRPQ 直接证据。应对 METIS、hypergraph、MMC/WISE | **强邻近** |

硬件感知方面，本次未检到针对 RPQ/CRPQ 的 learned hardware-aware autotuner。最可信的研究设想不是“让 LLM 猜 CPU/GPU”，而是以可测特征（frontier size、label selectivity、automaton states、memory pressure、PCIe transfer）训练小型 ranker，在 CPU automata、GPU RPQ engine、view-based plan 之间做 portfolio selection；必须纳入 cold/warm cache、不同 graph scale 和硬件迁移。

## 5. Evidence matrix：LLM 与图数据库

### 5.1 Text-to-Cypher/GQL/SPARQL：正确查询，不等于快查询

| 工作 | 任务/数据 | 执行证据 | latency/cost/nondeterminism | 代码/数据 | 分级与判断 |
|---|---|---|---|---|---|
| Ozsoy et al., **Text2Cypher** (GenAIK 2025) | 汇总清洗 44,387 NL-Cypher pairs，fine-tune 多种开源模型 | 主要指标为 Google-BLEU、Exact Match；没有优化后 query runtime | 未系统报告 serving cost；Exact Match 对等价 query 过严、对性能无解释力 | 数据公开，论文来自 Neo4j 团队 | **弱邻近**；证明 fine-tuning 改善生成，不证明 execution performance |
| Feng et al., **CypherBench** (ACL 2025) | 11 个 large-scale property graphs、7.8M entities、10K+ questions；zero-shot | Table 2：Claude 3.5 Sonnet Exec. 96.34%，但 execution accuracy 61.58%；GPT-4o 94.93%/60.18%；最佳 <10B 模型 EX 低于 20%。PSJS 揭示 MATCH graph grounding 错误 | 论文测 query result correctness，不报告生成成本/数据库 runtime 优化；闭源模型版本固定但不可长期复现 | [代码与数据](https://github.com/megagonlabs/cypherbench) | **直接证据（语义正确性）**；也是“可执行≠正确”的强反证 |
| Tiwari et al., **Auto-Cypher** (NAACL 2025) | LLM-supervised generation-verification，SynthCypher；fine-tune Llama-3.1-8B/Mistral-7B/Qwen-7B | 报告 Text2Cypher 与 graph-adapted SPIDER 的 generation/execution accuracy 增益 | verifier/data generation 引入额外 LLM 成本；未证明查询更快 | 论文声明 code/data release | **直接生成证据**；非 optimizer |
| Chauhan et al., **Mind the Query** (EMNLP Industry 2025) | 27,529 NL-Cypher、11 real-world graphs，附 Neo4j DB；schema/runtime/value checks + manual review | 有 grounded execution accuracy benchmark | benchmark paper，不是 optimizer；synthetic pipeline 仍有分布偏差 | 官方声明数据与 pipeline code 已发布 | **直接 benchmark 证据** |
| Cazzaro et al., **ZOGRASCOPE** (EMNLP Findings 2025) | 人工标注 property graph/Cypher；iid/compositional/length splits | 可做 execution-based semantic parsing 评估 | 重点是 compositional generalization，不是 plan speed | benchmark 资源公开性需按项目页复核 | **直接 benchmark 证据** |
| NL-to-SPARQL studies / SPARQLGEN | QALD/LC-QuAD/Bestiary/Spider4SPARQL；ontology/subgraph grounding、query execution | 代码仓库包含执行结果比较、syntax correctness、determinism 与时间；Bestiary 100 条人工 query，降低训练泄漏 | 多轮 agent/feedback 增加 latency；小 ontology 可全放 prompt，不代表 Wikidata-scale schema | [SPARQLGEN](https://github.com/danrd/sparqlgen)、[LLMs-for-SPARQL](https://github.com/SandroGT/LLMs-for-SPARQL/) | **直接正确性证据**；非性能优化 |
| **Text2GQL-Bench** (2026 preprint) | 多 graph query languages/domains 的 Text-to-GQL benchmark | 以 executable graph query 与多语言比较为目标 | 近期预印本，复现/审稿成熟度低；仍不是 optimizer | artifact 待核验 | **直接 benchmark（近期）** |

因此，Text-to-Cypher/SPARQL 的合理系统结构是：LLM 负责 intent/schema linking 与候选 AST，确定性 compiler/type checker、read-only policy、cardinality guard、`EXPLAIN`/sandbox execution 负责安全和 correctness；真正的 physical optimization 交给 cost model/engine。生成查询还应同时评估：result equivalence、超时率、DB hits/intermediate cardinality、execution latency、LLM latency/token cost、重复运行方差，而不是只看 BLEU。

### 5.2 LLM rewriting、plan suggestion 与 tuning：有性能证据，但主要来自 SQL

| 工作 | 核心做法与 evidence location | 是否真实改善性能 | 代价/正确性 | 对图查询的可迁移性 | 分级 |
|---|---|---|---|---|---|
| Tan et al., **LLM-QO** (2025 preprint) | LLaMA3-8B，经 QIT + DPO，直接生成 PostgreSQL plan；§7、Fig. 9 测 plan generation latency | IMDB/JOB-light/DSB 平均 execution time 相对 PostgreSQL 改善 5.6%/8.6%/68.7%；与 Oracle、Bao、HybridQO 比较 | 单 A100/H100 推理，复杂 query 更慢；batch 才能降低平均 latency。训练 labels 来自多个现有 optimizer，计划 validity 仍需 parser/engine；8B GPU serving 远重于传统 cost model | operator vocabulary 可改为 graph operators，但需要大量真实 plans/preference data；在线短图查询可能无法摊销 | **强邻近（端到端）** |
| Yao et al., **LLMOpt** (2025 preprint) | LLM 生成候选或 list-wise 选择，JOB/JOB-EXT/Stack | 报告超 PostgreSQL/Bao/HybridQO，LLMOpt(S) 强调 inference/quality 平衡 | 离线 fine-tune；开放性与独立复现仍弱 | 适合研究“候选选择”，不宜直接自由生成 graph plan | **强邻近** |
| Yuan et al., **LLM-R²** (PVLDB 2024/25) | database-aware SQL rewrite；论文单列 rewrite latency，并把 rewrite + execution 合计 | 有 workload execution speedup，并显式问 saving 能否覆盖 rewrite latency | vanilla LLM 在 IMDB 102 次中失败 31 次；需要 DB knowledge/validation | 迁移 Cypher rewrite 时必须有等价性 oracle；RPQ rewrite 等价性更难 | **强邻近/批评证据** |
| **R-Bot** (PVLDB 2025) | 从规则与反馈生成 SQL rewrites，对 learned rewrite/GPT-4/3.5 比较；指标含 query latency 与总 latency | 报告真实 DB execution 与 end-to-end latency | 依赖 Calcite rules，portable 性有限；LLM 仍需验证 | 可仿照把 Cypher/RPQ 等价 rewrite rules 编成受限 action space | **强邻近** |
| **LITHE** (EDBT 2026) | semantic validation、cost filter、MCTS refine 的 rewrite advisor | 比 GenRewrite/LLM-R² 更稳且 execution speedup 更高 | rewrite latency 超简单 LLM baseline 2×以上；pipeline 复杂 | 说明“LLM + validator + cost model”比纯生成可靠 | **强邻近** |
| Lao et al., **GPTuner** (PVLDB 2024) | GPT-4 从 manuals/forums 提取 knob knowledge，缩小 search space，再用 coarse-to-fine BO | PostgreSQL/MySQL，TPC-H/TPC-C；相对 SOTA 平均 16× 更快找到更好配置，最好 performance +30% | LLM 主要是 offline knowledge extraction，并非每次 query；baseline 含 DB-BERT 与非文本 tuner；API 成本未成为在线瓶颈 | 很适合 graph DB 的离线 knob/search-space pruning，但需以 vendor manuals + BO-only 做 ablation | **强邻近（最适合迁移）** |

### 5.3 Runtime log analysis 与 DB agents

| 工作 | 证据 | 是否闭环改善性能 | 风险/成本 | 分级 |
|---|---|---|---|---|
| Zhou et al., **D-Bot** (PVLDB 2024) | 539 anomalies、6 applications；knowledge extraction + tool retrieval + tree search + multi-agent；相对传统方法/vanilla GPT-4 提升 root-cause diagnosis；报告在 10 min 内而 DBA 可能需 hours | 主要是 root cause/report correctness；不是每个 case 都验证自动 remediation 后的 performance recovery | 多轮 tree/multi-agent latency、token cost；benchmark anomaly 注入与真实生产仍有差距。代码 [DB-GPT](https://github.com/TsinghuaDatabaseGroup/DB-GPT) | **直接 DB diagnosis，强邻近 graph DB** |
| Chen et al., **DBA-Bench** (2026 preprint) | 106 live PostgreSQL scenarios、848 automated runs；读写工具、metrics/logs/SQL/instance management；best automated Safe Pass 17.9%，Human DBA 93.4%；总体 Diagnosis 32.7%、Outcome 19.6%、Safe Pass 12.4% | 明确以 recovery/fault elimination 为 outcome，不只文字答案；结果显示当前 agents 尚不可靠 | 复杂 fault 上 Safe Pass 7.6%；unscoped intervention、missing safeguards、causal-chain truncation。模型/API 成本随多轮工具调用上升 | **强反证（生产近似、非图）** |

对 graph DB agent，最低安全门槛应为 read-only 默认、写操作显式白名单、timeout/cardinality budget、shadow database、query plan diff、rollback 和 deterministic post-condition。把 LLM 的自然语言诊断准确率直接解释为“数据库性能改善”是不成立的。

## 6. 批评方法学：如何判断“真正优化”

### 6.1 主要混淆

1. **q-error 不等于 plan quality。** Han et al. 的 comprehensive CE benchmark 将 estimator 接入 PostgreSQL 后发现 q-error 不能体现不同 subplan 的重要性；Flow-Loss 甚至能以更差 q-error 得到更好 plan cost/runtime。图 CE 论文若只报 q-error，应标为组件级，不可宣称优化器更快。
2. **execution accuracy 不等于 execution latency。** CypherBench 的 `Exec.` 是可执行比例，`EX` 才是结果正确率；二者都不回答 plan 是否高效。必须另测 DB runtime/DB hits/intermediate results。
3. **execution-only latency 不等于 end-to-end latency。** SPARQL RL poster 已给出反例：较好 join plan 的 execution saving 被 20–1000ms 级 planning 吞掉；LLM rewrite/plan generation 通常是 0.1–数秒量级，更需总计。
4. **best-case speedup 不等于 workload value。** 报告 median、p95/p99、timeouts、regressions 和 geometric/total workload time；对超时采用 capped penalty 并做 sensitivity analysis。
5. **同模板 split 会泄漏 workload structure。** 应按 query template、graph、schema、time 分割；至少包含 in-distribution、unseen template、data update、cross-graph/hardware 四格。
6. **候选生成器决定上界。** Bao/Lero/SUBLIME 类 selector 只能从候选 portfolio 选；必须报告 oracle selector、candidate coverage 与候选生成时间。
7. **训练数据采集不是免费。** 真实 plan labels 常需执行慢计划；总成本应为 label generation + training + inference + drift maintenance + failed query penalty。

### 6.2 推荐统一成本函数

对 workload \(W\)，不要只最小化预测误差，建议报告：

\[
C(W)=T_{collect}+T_{train}+\sum_{q\in W}(T_{LLM/ML}(q)+T_{plan}(q)+T_{exec}(q))+\lambda_f N_{wrong}+\lambda_s N_{unsafe}+T_{maintenance}.
\]

在线 amortized break-even query count 可写为：

\[
N^*=\frac{T_{collect}+T_{train}+T_{maintenance}}{\mathbb{E}[T_{baseline}-T_{learned, e2e}]},
\]

若分母在 confidence interval 内不显著大于零，就不能声称部署有净收益。对 LLM API 还需加入 token monetary cost 与 model/version drift；对本地 LLM 加 GPU amortization、显存和 batching wait。

### 6.3 必须的强 baseline

- Cardinality：exact/true-cardinality oracle、label/predicate counts、independence/uniformity、sampling、summary/sketch、LMKG/GNCE（若适用）。
- RPQ：Waveguide cost-based plans、Nguyen unit-subquery cost、Pang Monte Carlo + AODC；若是 CRPQ，再加 conventional join enumeration 与 runtime reoptimization。
- Plan/algorithm selection：single-best algorithm、handwritten decision tree、random、native optimizer、oracle portfolio、简单 XGBoost/LightGBM ranker；不能只与大模型消融比较。
- Adaptivity：LIP/AJA 或等价 runtime feedback baseline、plan cache、query feedback reoptimization。
- Text-to-query：template/rule parser、retrieval + constrained decoder、小模型、frontier LLM；语法、schema、result equivalence、performance 四级分别报告。
- Tuning/agent：vendor defaults、manual heuristic、random/SMAC/BO、DB-BERT/GPTuner style knowledge prior；任何写操作用 safety checker 与 post-condition。
- Partitioning：hash/random、METIS/hypergraph、WISE/MMC/WawPart；报告 migration、replication、storage 和 workload shift 后 recovery time。

## 7. 可迁移性矩阵

| 来源能力 | 迁移到 BGP/SPARQL | 迁移到 Cypher pattern | 迁移到 RPQ/CRPQ | 判断 |
|---|---:|---:|---:|---|
| LMKG/GNCE query encoding | 高 | 中 | 低 | RPQ 需 automaton/closure state，不能直接把长 chain 当 RPQ |
| Bao/Lero plan ranking | 中高 | 中高 | 中 | 前提是图引擎能产生稳定候选与 hint/control API |
| SUBLIME algorithm portfolio | 中 | 高 | 中高 | 机制最可迁移，但需要 RPQ/CRPQ 专用算法池和特征 |
| Zero-shot cost model | 中 | 中 | 中 | operator vocabulary 与 graph/hardware descriptors 要重构 |
| LLM-QO direct plan generation | 低 | 中 | 低 | correctness、latency 和 plan grammar 风险高，训练 labels 昂贵 |
| GPTuner offline knowledge prior | 高 | 高 | 高（系统参数层） | LLM 不在在线路径，是较稳妥迁移方式 |
| Text2Cypher/SPARQL agent | 高（接口层） | 高 | 中 | 可生成 query，但不能替代 physical optimizer |
| D-Bot log/tool workflow | 中高 | 中高 | 中高 | DBMS-agnostic 层可迁移，需 graph-specific metrics/runbooks |

## 8. 候选硕士方向：证据、baseline 与失败条件

### 方向 A：RPQ/CRPQ 的轻量 cardinality residual model（优先级高）

**研究设想。** 以 Pang/Nguyen/Waveguide 的估计为 base，学习 residual 或 uncertainty，而不是端到端替代。输入 automaton states、label-transition counts、bound endpoints、closure depth proxy、采样统计；输出 plan-sensitive cardinality interval。

- 证据基础：RPQ 传统 cost/CE 能带来实际加速；BGP learned CE 能降低 q-error；但二者交叉单元为空。
- 强 baseline：Pang Monte Carlo、Nguyen USCM、Waveguide、pure XGBoost、true-cardinality oracle。
- 主要指标：plan regret、workload runtime、planning latency、p95 q-error、update cost；按 regex operator（concat/union/star/plus/inverse）分层。
- 必须失败判据：若 e2e runtime 不显著优于 Pang/Nguyen，或 planning overhead > saving，结论应为 negative result；不能以 q-error 改善替代。
- 可行性：不需要 LLM；小模型 + 可解释 residual 适合硕士周期。

### 方向 B：RPQ/CRPQ algorithm portfolio selector（优先级最高）

**研究设想。** 借鉴 SUBLIME，在 automata product、rare-label decomposition、view-based、CPU/GPU/cuRPQ 等候选间选择；以 censored runtime/timeout-aware ranking 训练。

- 证据基础：SUBLIME 在 subgraph matching 上最多提升 embeddings/s 36%；Waveguide 表明 RPQ plans 可相差 orders of magnitude。
- 强 baseline：single best、规则（rare label/graph density/query automaton size）、Pang cost selector、oracle portfolio。
- 训练成本：离线执行候选最昂贵；用 racing、survival loss、active sampling，完整报告 GPU-hours/CPU-hours。
- 迁移测试：unseen graph、unseen regex shape、unseen scale、unseen hardware 四种 holdout。
- 失败判据：selector 不得只在同 graph/query-template random split 胜出；oracle gap 必须报告。

### 方向 C：受约束的 LLM-to-Cypher/RPQ + 性能守卫（优先级中高）

**研究设想。** LLM 只输出 typed logical AST/intent；grammar-constrained compiler 生成 Cypher/SPARQL；以 `EXPLAIN` cardinality、read-only rule、timeout 和 query budget 拦截；必要时从等价模板中选择低成本版本。

- 证据基础：CypherBench 表明高 executable rate 仍有约四成语义错误；Mind the Query 提供可执行 Neo4j datasets。
- 强 baseline：template parser、RAG few-shot、small fine-tuned model、frontier model、LLM+retry；都测相同 schemas。
- 指标：result EX、unsafe rate、DB hits、DB latency、LLM latency/token cost、五次重复 determinism、schema/version drift。
- 失败判据：任何 performance rewrite 必须先通过 result-equivalence/property-based tests；无法证明等价的 rewrite 只能作为 DBA suggestion。

### 方向 D：Graph DB knob/workload tuning 的 offline knowledge prior（优先级中）

**研究设想。** 仿 GPTuner 从 Neo4j/GraphDB/Jena/JanusGraph manuals 提取 knob-range/interaction，LLM 只离线生成结构化先验，在线由 BO/SMAC 实测。

- 强 baseline：vendor defaults、random、SMAC/BO-only、手工 expert ranges。
- 端到端：LDBC SNB、WatDiv/BSBM、RPQ workload；优化 p95 latency/throughput，加入 restart/tuning wall time。
- 风险：manual knowledge 可能版本过期；结构化条目需 provenance 与 version pin。

### 方向 E：Graph DB incident diagnosis agent with safe remediation（优先级中低）

**研究设想。** 构建小型 benchmark：stale statistics、missing index、memory pressure、hot partition、bad RPQ、cache pollution；agent 先诊断，后在 shadow instance 上执行修复。

- 证据基础：D-Bot 对 diagnosis 有正面结果；DBA-Bench 对 Safe Pass 给出强烈负面结果。
- baseline：rule engine、retrieval-only、single LLM、tree agent、human checklist。
- 失败判据：必须以 performance recovery + safety + rollback 成功共同判定；只有文字 root cause 不算闭环。

## 9. 负面发现与不应做的论证

- 不应写“LMKG/GNCE 已解决 RPQ cardinality”；它们没有 regular-expression/Kleene closure 语义。
- 不应写“Text2Cypher 提升图查询性能”；公开证据主要是生成或结果准确率。
- 不应以“valid/executable query”作为 correctness；CypherBench 的 `Exec.` 与 `EX` 差距直接反驳。
- 不应只与 PostgreSQL/默认 optimizer 比较并忽略 adaptive baseline；LIP+AJA 显示简单方法可能更稳。
- 不应忽略 optimizer decision latency；ESWC SPARQL RL 的 planning overhead 是图查询中的直接警示。
- 不应默认更大的 LLM 更适合在线优化：传统 cost model/GBDT inference 通常微秒到毫秒、确定、可本地部署；8B LLM 需要 GPU，生成是自回归且有随机性。只有当查询本身很慢、决策可缓存/批处理、或 LLM 离线使用时才可能 break even。
- 不应把 relational SQL 结果直接外推至 graph RPQ/CRPQ；图遍历的 frontier explosion、cycles、closure、duplicate elimination 和 path semantics 都改变了 cost landscape。
- 不应把最新 2026 preprint 当成熟共识。FICE、Text2GQL-Bench、DBA-Bench 提供重要方向/反例，但仍需后续审稿与独立复现。

## 10. 对 RQ 的回答

**RQ1。** 图查询 learned methods 已在 BGP cardinality accuracy、部分 SPARQL join ordering、approximate graph reasoning 和 subgraph algorithm selection 上显示作用，但可重复的端到端证据远少于组件指标。直接 RPQ/CRPQ learned cardinality/optimizer 证据在本次检索中为空；强端到端 RPQ evidence 仍来自非学习的 Waveguide、Nguyen cost functions 和 Pang 的 sampling/view planning。

**RQ2。** LLM 已能生成并执行 Cypher/SPARQL，但正确率与性能是两道独立门槛。CypherBench 证明“可执行但错误”仍普遍；图领域尚缺可信 LLM physical optimization 证据。LLM-QO、R-Bot/LITHE、GPTuner 和 D-Bot 证明 LLM 可在 SQL plan/rewrite、离线 tuning knowledge、diagnosis 中创造价值，但 online latency、nondeterminism、semantic equivalence 和 safe remediation 使其不宜直接替代轻量 cost model。

**RQ3。** 最可取的硕士方向是（1）传统 RPQ cost model 上的轻量 residual/uncertainty，（2）SUBLIME 式 RPQ/CRPQ algorithm portfolio selection，（3）受约束 Text-to-Cypher/RPQ + deterministic performance guard。它们共享一个原则：**LLM/ML 提供候选或校正，规则、cost model 与真实执行提供裁决**；最终评价必须是 amortized end-to-end runtime/资源/正确性，而非 proxy metric。

## 参考文献（已核验元数据）

[1] A. Davitkova, D. Gjurovski, S. Michel, “LMKG: Learned Models for Cardinality Estimation in Knowledge Graphs,” EDBT, 2022.

[2] T. Schwabe, M. Acosta, “Cardinality Estimation over Knowledge Graphs with Embeddings and Graph Neural Networks,” Proceedings of the ACM on Management of Data, 2024, DOI 10.1145/3639299.

[3] F. Teng, H. Li, S. Di, L. Chen, “Cardinality Estimation on Hyper-relational Knowledge Graphs,” arXiv:2405.15231, 2024.

[4] T. Schwabe, L. Ketzer, M. Acosta, “Fully Inductive Cardinality Estimation,” arXiv:2607.28311, 2026.

[5] N. Yakovets, P. Godfrey, J. Gryz, “WAVEGUIDE: Evaluating SPARQL Property Path Queries,” EDBT, 2015.

[6] V.-Q. Nguyen, Q.-T. Huynh, K. Kim, “Estimating Searching Cost of Regular Path Queries on Large Graphs by Exploiting Unit-subqueries,” Journal of Heuristics 28(2), 149–169, 2022.

[7] Y. Pang, L. Zou, J. X. Yu, L. Yang, “Materialized View Selection & View-Based Query Planning for Regular Path Queries,” Proceedings of the ACM on Management of Data 2(3), Article 152, 2024, DOI 10.1145/3654955.

[8] M. H. Namaki, F. A. R. R. Chowdhury, M. R. Islam, J. R. Doppa, Y. Wu, “Learning to Speed Up Query Planning in Graph Databases,” ICAPS 27, 443–451, 2017.

[9] R. Eschauzier, R. Taelman, M. Morren, R. Verborgh, “Reinforcement Learning-based SPARQL Join Ordering Optimizer,” ESWC Satellite Events, LNCS 13998, 43–47, 2023.

[10] B. Warnke, K. Martens, T. Winker, et al., “ReJOOSp: Reinforcement Learning for Join Order Optimization in SPARQL,” Big Data and Cognitive Computing 8(7), 71, 2024.

[11] G. Kuraya, K. Skitsas, D. Mottin, P. Karras, D. Amagata, Y. Sasaki, “Sublime: Selecting Subgraph Matching Algorithms via Machine Learning,” Proceedings of the ACM on Management of Data 4(3), Article 238, 2026, DOI 10.1145/3802115.

[12] R. Marcus, et al., “Neo: A Learned Query Optimizer,” PVLDB 12(11), 1705–1718, 2019.

[13] R. Marcus, et al., “Bao: Making Learned Query Optimization Practical,” SIGMOD, 2021.

[14] B. Yang, et al., “Balsa: Learning a Query Optimizer Without Expert Demonstrations,” SIGMOD, 2022.

[15] R. Zhu, et al., “Lero: A Learning-to-Rank Query Optimizer,” PVLDB 16(6), 1466–1479, 2023.

[16] Y. Zhang, Y. Chronis, J. M. Patel, T. Rekatsinas, “Simple Adaptive Query Processing vs. Learned Query Optimizers: Observations and Analysis,” PVLDB 16(11), 2962–2975, 2023.

[17] H. Han, et al., “Cardinality Estimation in DBMS: A Comprehensive Benchmark Evaluation,” PVLDB 15(4), 752–765, 2022.

[18] P. Negi, et al., “Cost Models for Big Data Query Processing: Learning, Retrofitting, and Our Findings,” SIGMOD, 2020.

[19] B. Hilprecht, C. Binnig, “Zero-Shot Cost Models for Out-of-the-box Learned Cost Prediction,” PVLDB 15(11), 2361–2374, 2022.

[20] H. Mao, et al., “Learning Scheduling Algorithms for Data Processing Clusters,” SIGCOMM, 2019.

[21] R. Marcus, O. Papaemmanouil, “WiSeDB: A Learning-based Workload Management Advisor for Cloud Databases,” PVLDB 9(10), 780–791, 2016.

[22] P. Negi, et al., “Steering Query Optimizers: A Practical Take on Big Data Workloads,” SIGMOD Industry, 2021.

[23] D. Van Aken, A. Pavlo, G. J. Gordon, B. Zhang, “Automatic Database Management System Tuning Through Large-scale Machine Learning,” SIGMOD, 2017.

[24] G. Li, et al., “QTune: A Query-Aware Database Tuning System with Deep Reinforcement Learning,” PVLDB 12(12), 2118–2130, 2019.

[25] M. G. Ozsoy, L. Messallem, J. Besga, G. Minneci, “Text2Cypher: Bridging Natural Language and Graph Databases,” GenAIK, 100–108, 2025.

[26] Y. Feng, S. Papicchio, S. Rahman, “CypherBench: Towards Precise Retrieval over Full-scale Modern Knowledge Graphs in the LLM Era,” ACL, 2025.

[27] V. Chauhan, S. Raj, S. Mujumdar, A. Saha, A. Jain, “Mind the Query: A Benchmark Dataset towards Text2Cypher Task,” EMNLP Industry, 1890–1905, 2025.

[28] J. Tiwari, et al., “Auto-Cypher: Improving LLMs on Cypher Generation via LLM-supervised Generation-verification Framework,” NAACL, 2025.

[29] J. Tan, et al., “Can Large Language Models Be Query Optimizer for Relational Databases?” arXiv:2502.05562, 2025.

[30] J. Lao, et al., “GPTuner: A Manual-Reading Database Tuning System via GPT-Guided Bayesian Optimization,” PVLDB 17, 1939–1952, 2024.

[31] X. Zhou, et al., “D-Bot: Database Diagnosis System using Large Language Models,” PVLDB 17(10), 2514–2527, 2024.

[32] J. Chen, et al., “DBA-Bench: A Production-Fidelity Benchmark for LLM-Based Database Operations Agents,” arXiv:2607.22165, 2026.

[33] Z. Li, H. Yuan, H. Wang, G. Cong, L. Bing, “LLM-R²: A Large Language Model Enhanced Rule-based Rewrite System for Boosting Query Efficiency,” PVLDB 18(1), 53–65, 2024.

[34] Z. Sun, X. Zhou, G. Li, X. Yu, J. Feng, Y. Zhang, “R-Bot: An LLM-based Query Rewrite System,” PVLDB 18(12), 5031–5044, 2025.

[35] S. Dharwada, H. Devrani, J. R. Haritsa, H. Doraiswamy, “LITHE: A Query Rewrite Advisor using LLMs,” EDBT, 233–246, 2026.

[36] S. Lyu, L. Ban, Z. Wu, et al., “Text2GQL-Bench: A Text to Graph Query Language Benchmark,” arXiv:2602.11745, 2026.

[37] F. Cazzaro, J. Kleindienst, S. Márquez Gomez, A. Quattoni, “ZOGRASCOPE: A New Benchmark for Semantic Parsing over Property Graphs,” Findings of EMNLP, 2025.

[38] P. Peng, S. Ji, M. T. Özsu, L. Zou, “Minimum Motif-Cut: A Workload-aware RDF Graph Partitioning Strategy,” VLDB Journal 33, 1517–1542, 2024.

[39] P. Peng, L. Zou, L. Chen, D. Zhao, “Query Workload-based RDF Graph Fragmentation and Allocation,” EDBT, 2016.

[40] A. Priyadarshi, K. J. Kochut, “WawPart: Workload-Aware Partitioning of Knowledge Graphs,” IEA/AIE, LNCS 12798, 383–395, 2021.
