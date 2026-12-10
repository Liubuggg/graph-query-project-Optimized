# RPQ/CRPQ 三矩阵研究实现

本目录实现从查询、固定图统计、物理计划矩阵到代价学习、软矩阵搜索、硬计划检查和执行任务导出的流程。公共入口为 `python -m physical_plan.research`。源代码依赖项目中的 `query_representation` 和 `physical_plan/optimizer/reference.py`，迁移时一起保留这两个包。神经网络依赖 Python 3.10+、PyTorch 2.2+，本地验证使用 Python 3.11 / PyTorch 2.3 的 CPU 环境。

## 数据与模型的接口

- `representation.py` 建立固定坐标、语法作用域、端口、固定 44 维节点属性 X，以及物理矩阵 M、统一入口和绑定次序矩阵 U。逻辑查询结构与变量关系在 Layout 中保存。WALK 与 JOIN 的决策共同进入 U。
- `validate_plan` 检查硬计划的覆盖、作用域、绑定接口、方向与投影。`encode_program` 与执行程序支持往返校验。闭包体的局部端口具有独立作用域。
- `interfaces.py` 从已选计划推导消费边的相关绑定和闭包循环接口。推导结果用于检查与后端交接。
- `representation_reference.py` 提供查询逻辑求值与物理计划关系求值，用于小图结果对拍。
- `backend.py` 输出完整 task，同时尝试降低到当前 cuRPQ 原生入口。无法降低的任务保留完整矩阵及程序和原因。
- `model.py` 使用 44→128 特征嵌入、三层关系 GNN、环境条件 FiLM、sum/attention pooling 与 MLP。时间、显存和完成概率为输出头，物化工作量为可选辅助监督。不存在 GRU。
- `train.py` 进行监督学习、同条件计划排序、超时删失监督和 checkpoint 保存。缺失显存或工作量标签时跳过相应监督。错误答案与不支持任务不进入训练。
- `search_constraints.py` 与 `search.py` 固定模型参数，通过温度、掩码与结构惩罚更新软 M/U，再解码并检查硬计划。固定编码与训练阶段相同。最终通过代价模型重评分硬计划，保留有效解和搜索记录。

环境输入是规划前可获得的 `free_gib`、`budget_gib`、`utilization`。前三维使用 log1p 显存数值和利用率，另外三维指示是否已知，共 6 维，再编码为 32 维。这里显存单位为 GiB，利用率为 [0,1]。未测得的值通过缺失位表达。执行结束后的峰值显存、物化字节和运行时间只作为监督标签。

排序比较分组包含图、查询、执行器、协议、输出模式、资源类别、设备、预算、点对容量及超时阈值。训练入口要求同一计时协议。搜索检查输出模式与 checkpoint 一致。显存、时间标签的变换在 `train.targets` 中统一定义。

## 本机可执行的流程

以下命令在仓库根目录执行，输出目录应使用新路径。`graph.tsv` 每行三个字段，格式为 `源顶点 标签 终顶点`，顶点为整数。

```bash
python -m physical_plan.research snapshot --graph graph.tsv --out snapshot.json
python -m physical_plan.research encode --query 'Q(x,z)=a*(x,y) AND b(y,z)' --snapshot snapshot.json --out task.json
python -m physical_plan.research export task.json --out request.json
python -m physical_plan.research export task.json --format planir --out plan.tsv
python -m physical_plan.research prepare --query 'Q(x,z)=a*(x,y) AND b(y,z)' --snapshot snapshot.json --limit 24 --seed 1 --out pool
python -m physical_plan.research workload --snapshot snapshot.json --families 120 --variants 2 --seed 1 --out workload.json
```

`prepare` 为离线标签采集准备不同硬计划并记录支持情况。在线 `search` 从软矩阵搜索，不读取该候选池。`assemble` 允许手工指定已选计划，详细指令实例见 `fixtures/forum_partitions.json`。其中五份原生 PlanIR 已保存在 `fixtures/forum_planir/`，每份都可单独交给 `curpq_crpq_gpu --plan-file`。

小图可以用独立逻辑求值器生成完整集合基准。

```bash
python -m physical_plan.research oracle --query 'Q(x,z)=a*(x,y) AND b(y,z)' --snapshot snapshot.json --out oracle.json
```

全量逻辑 oracle 使用内存关系求值。大型数据应提供独立验证得到的 oracle 元数据，不能在大图上直接套用小图求值过程。元数据包含 `query_id`、`graph_id`、`method`、`level`、`count`，完整去重集合校验还包含规范排序结果的 `sha256`。层级 A 表示完整集合校验，B 表示独立精确计数，C/D 保留诊断记录。生成方式与实际验证强度必须相符。

## 有 GPU 后的采集与训练

```bash
python -m physical_plan.research collect --pool pool/pool.json --snapshot snapshot.json --oracle oracle.json --family family-001 --bin-dir /path/to/cuRPQ/bin --repeats 3 --deadline 900 --out train-runs
python -m physical_plan.research train --train train-runs --validation validation-runs --out cost.pt --device cpu --epochs 30
python -m physical_plan.research search --query 'Q(x,z)=a*(x,y) AND b(y,z)' --snapshot snapshot.json --checkpoint cost.pt --steps 200 --restarts 4 --out search-result
python -m physical_plan.research evaluate --runs test-runs --checkpoint cost.pt
```

`--gpu-uuid` 在采集或搜索前测量指定设备。也可以在搜索时传 `--environment environment.json`。训练集和验证集需要分别准备，命令不会自动把同一查询的计划随机分开。当前实现检查族与模板泄漏。跨图实验还需按图来源及其派生规模分组，避免同源图泄漏。

每次采集保存 task、原生命令、stdout/stderr、实际计划证据、结果基准、环境和 run.json。采集可恢复，任务身份及执行器改变后会产生新的运行身份。只有符合结果和物理执行校验条件的记录进入训练。

原生计时口径为进程执行与最终 DISTINCT 投影的墙钟，事后审计哈希的开销另计。当前 cuRPQ 的 RPQ PlanIR `collect` 会强制运行 CPU oracle，采集器将其标记为验收用途并排除训练标签。RPQ/CRPQ 的纯 GPU 公平性能标签需要后端补充统一计时或关闭内置校验的能力。单独 `count` 的输出变量需满足原生计数口径，接口会检查。

`search` 默认要求最终方案可被当前原生入口降低。`--all-rules` 允许输出研究空间中的完整任务，交给后续完整 DAG 后端。`--whole-executable` 支持新后端，协议见交接文档。

## 验证范围与研究边界

本地 24 项测试覆盖矩阵检查、独立结果对拍、训练/重载/梯度搜索、采集失败及恢复、原生解析与 CPU 核心对拍。测试中的模拟运行时标签只用于检查软件流程。当前尚无本次实现的 GPU 验收或真实训练效果结论。

```bash
python -m unittest discover -s physical_plan/research/tests -v
```

将 `CURPQ_HOST_CONFORMANCE` 设置为由 `tests/native_conformance.cpp` 和 cuRPQ CPU 核心编译得到的程序，可启用原生对拍。无此程序时对应测试跳过。

可用 `python -m physical_plan.research.handoff acceptance` 生成原生 WCOJ、相关点对验证、保留内部变量的融合 WALK 及两种显式闭包任务。每份都包含独立的答案基准。搜索成功导出原生 PlanIR 时，可直接使用输出目录下的 plan.tsv，投影仍以 task.json 中的输出列为准。

当前硬计划支持常规嵌套正则、带作用域的闭包体、WALK、关系连接和显式 FIX 的组合；跨原子融合支持简单路径和有锚点的环。若片段边界上有后续仍需使用的变量，解码器会在 WALK 的 retained_ports 中明示，原生端点入口会拒绝该任务。通用多分支带寄存器自动机、任意每消费者批调度、增量缓存的跨轮完成协议尚需扩展。软惩罚辅助搜索，最终正确性由硬检查及对拍确认。解码和搜索采用近似方法，尚无全空间最优性或所有等价物理计划的完备性证明。

代码已具备本地流程和数据采集接口。开展正式训练前仍需 cuRPQ 补齐需要研究的完整执行能力，并在实际 GPU 上验收输出、计划忠实性和计时口径。

### Execution dataflow in the cost estimator

New training runs use checkpoint schema `curpq-cost-44-v2`. The P0 cost model
derives execution work from a validated M/V/U plan. It records index preparations
once per producer and records how each consumer reads the result. Direct WCOJ
label access, bound rows, pair verification, cache reads, UNION, aliases, and
closure input modes have distinct roles. The graph records cache direction and
port mappings for inspection. GNN messages use the edge roles, and preparation
counts are attached to their producer slots.

Offline training and final online scoring use the same exact derivation.
Gradient search uses continuous approximations of the same feature channels.
Legality, cache coverage, scope checks, and final lowering still use the hard
plan. The cost model derives features from planning inputs without using
observed counts or timing. Existing v1 checkpoints load their original model.
Run `train --no-execution-dataflow` to train that architecture as an ablation.

### SF1 CountOnly development experiment

`sf_snapshot` freezes audited first-round measurements from the published SF1
first batch. It includes confirmed execution timeouts as lower bounds, records
resource failures separately, quarantines count disagreements at query level,
and preserves source hashes and first-batch coverage.

`python -m physical_plan.research.sf_train --dataset DATASET --arm A --out RUN`
runs one arm. A uses the one-second transform. B changes the time scale alone.
C adds within-query ranking alone. D combines both. D-timeout adds
success-versus-timeout ordering and completion supervision as a diagnostic.
Use the same task snapshot, seeds and hardware protocol for all arms. The test
split stays outside fitting and checkpoint selection.

Checkpoints now store `model_config.time_scale_s`. Use
`model.time_to_seconds(predicted_log_time)` for all exported predictions.
`search --pilot-executable ... --output count` exports a checked CountOnly plan.
Risk-aware scoring is an explicit option for a supervised completion model.
Measure its ranking and optimization effects separately from the time scale.
