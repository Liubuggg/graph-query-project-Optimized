# GPU 环境条件化 RPQ/CRPQ 物理计划优化器

从仓库根目录运行。复用 query_representation 的 X_Q 和 physical_plan 的 decode_plan。
神经网络与张量后端需要 PyTorch 2.2+；cuRPQ GPU 执行需要编译启用 CUDA 和 PlanIR v1 的二进制，以及 nvidia-smi。不同执行后端分别训练模型。本机可用的 PyTorch 解释器是 /opt/anaconda3/envs/pathfinding/bin/python。

## 运行流程

工作负载使用 UTF-8 JSONL，每行包含 query_group、query、graph、deadline_s，另可指定 labels、memory_mib。graph 为 cuRPQ 的三列边表（整数起点、标签、整数终点），labels 为顶点和节点标签。相同模板的计划请使用相同 query_group；benchmark 使用独立于训练与验证的查询组。下面是一行工作负载的格式。

```json
{"query_group":"chain-with-closure","query":"Q(x,z)=a(x,y) AND (b/c*)(y,z) AND x!=z","graph":"curpq-plan-ir/data/example_edges.tsv","deadline_s":60}
```

1. 采集实际运行记录。训练文件至少含两个查询组；对小图默认用集合参考执行器生成正确答案并核对摘要。大图可同时提供离线 stats 和 answer_sha256，以免重复全图参考求值。摘要算法对排序后的不同投影元组逐行写入紧凑 JSON 并计算 SHA-256。
2. 训练环境条件化估价器。默认按组留出约 20% 作验证，保存验证损失最低的权重。每条样本包括实际执行的 M、Pi、执行前环境、图统计及实测标签。
3. 在线优化。请求文件包含 query 和 context；context 包含 stats、environment、deadline_s。stats 可用 stats 子命令生成；--gpu 在搜索前读取当前设备。输出包含可复用的离散矩阵、物理计划图、预测值和规划耗时。
4. 运行最终计划或在独立测试工作负载上比较消融。所有路径均以执行命令所在目录为基准。

```sh
python -m physical_plan.optimizer collect train.jsonl --bin-dir /path/to/curpq/build --gpu 0 --limit 32 --output measured.jsonl
python -m physical_plan.optimizer train measured.jsonl --epochs 50 --output estimator.pt
python -m physical_plan.optimizer stats edges.tsv
python -m physical_plan.optimizer optimize request.json --checkpoint estimator.pt --native --gpu 0 --steps 40 --slot-budget 32 > selected.json
python -m physical_plan.optimizer lower selected.json > selected.planir.tsv
python -m physical_plan.optimizer execute selected.json --graph edges.tsv --bin-dir /path/to/curpq/build --gpu 0 --deadline 60
python -m physical_plan.optimizer benchmark heldout.jsonl --checkpoint estimator.pt --bin-dir /path/to/curpq/build --output comparisons.jsonl
python -m physical_plan.optimizer evaluate comparisons.jsonl
```

张量后端采集、执行及 benchmark 使用 `--backend tensor --tensor-device cuda:0`；本地 CPU 验收使用 `--backend tensor --tensor-device cpu`。规划器的 --device 控制神经网络运行设备。CPU 采集的 environment 为 {"cpu_reference":1}。独立检查候选可用 `generate query.txt --limit 32`，输出每行一份合法 bundle。将其中单份输入 `reference bundle.json --graph edges.tsv` 可取得完整去重答案。

## 计划空间和两个阶段

离线采样的生成规则基于查询树和变量端口，支持整段自动机、串接切分、分支合并、显式闭包、不同位置的全量物化、同定义多次消费、相连原子的融合、上游绑定驱动的扩展与点对验证，以及二元或多输入连接。基线和随机化组合共同生成限定预算的合法候选。槽号及属性词表随候选生成；评分时统一填充空槽，遮蔽无效节点。候选采样及查询分组支持固定随机种子。

估价器按 128 维三层关系 GNN、32 维环境表示、可选 FiLM、求和及注意力汇总、三个预测头实现。输入同时使用查询节点/标签、端口角色、输出位置、算子、归属、通道属性和图规模；存在逐标签统计时注入对应节点。时间及显存回归使用 log1p 单位，超时仅施加时间下界；完成概率以限时为条件。OOM 与超时进入完成分类。错误答案及执行错误不参与训练。没有峰值监督的检查点将峰值预测显示为 null，并拒绝显存约束搜索。

在线规划直接从 X_Q、K 个空槽及后端能力建立 B、A、T、属性和变量顺序分数。冻结估价器后，梯度只更新这些分数。语法兼容性、空槽、对角连线使用硬掩码或参数化约束；覆盖、输入数与无环性参与连续目标。最后进行一次受预算约束的构造式解码，按树的作用域选择融合或拆分，用 A 分数组合服务、缓存和连接。查询语义确定的列映射、过滤与投影由规则恢复。解码为贪心投影，存在其他合法解也可能得分更高。原生模式约束为已有 PlanIR v1 可表达的子空间。--slot-budget 指执行容量；离线 generate/collect 的 --limit 指采集计划数。属性汇总与变量顺序的特征模式已更新，训练与在线规划使用 v2 检查点。

## 执行与实验口径

| 后端 | 可执行内容 | 测量 |
|---|---|---|
| cuRPQ PlanIR v1 | 原子正向/反向、顶层串接分段、段内访问方向与复用、原子物化和 WCOJ 次序。查询结果按原始变量顺序在调用端投影去重。每次执行先调用二进制的 --validate-plan。 | 进程开始至完整投影完成的墙钟时间，另记录按进程采样的 GPU 显存 MiB。短任务可能没有可用显存样本。 |
| PyTorch 张量执行器 | 生成规则的五类算子；NFA 维护种子与当前位置，FIX 按新增端点推进，多输入连接按变量前缀逐层扩展，支持共享生产者。CPU 和 CUDA 走同一套张量逻辑。 | 在独立进程执行，父进程计时并执行截止时间。CUDA 峰值为张量分配器的 max_memory_allocated；CPU 留空。 |
| Python 集合参考执行器 | 用关系复合及闭包计算独立答案，适合小图核对。 | 用于完整结果验证。 |

收集与 benchmark 输出为追加式实验记录，每次使用新的目标文件。时间包含进程启动、图加载、结果搬运和投影；验证命令独立，benchmark 将规划时间另行记录。GPU 原生采样峰值与张量分配器峰值口径不同。正式实验建议固定二进制与设备、重复运行并单列预热。张量 FIX 按本轮新增端点请求循环体，并保留起点相关性。MAT 可完整物化，也可按前沿键缓存；即使某个键没有后继，缓存仍记录该键已经完成。当前单键缓存用于循环体访问。跨设备并行和任意自定义后端协议需要单独实现。直接输入手写计划时，应使用后端支持的协议。

benchmark 包含固定计划、固定路径原子边界、关闭梯度搜索、完整搜索。用 train --no-film 独立训练后，通过 benchmark --no-film-checkpoint 加入 FiLM 消融。evaluate 在相同查询、图和记录环境下计算成功计划相对已测最佳的比值，同时列出失败状态。采集环境若逐次不同，应按实验设计分层，避免把不同环境下的最小时间当作该环境的最优值。

## 文件

| 文件 | 职责 |
|---|---|
| planning.py | 合法组合规则、槽分配、M/Pi 生成、复用已有解码器 |
| estimator.py | 查询与计划张量化、环境编码、关系 GNN、FiLM 和预测头 |
| training.py | 离线监督、超时处理、按组验证、保存与加载检查点 |
| search.py | 在线入口、冻结估价器、梯度步骤与最终离散估价 |
| matrix_space.py | B、A、T 和属性分数，能力掩码、软图及结构惩罚 |
| constrained_decode.py | 按语法作用域、绑定与槽预算将矩阵分数投影为离散计划 |
| curpq.py | 将可表达的物理计划翻译为原生 TSV，并恢复查询投影 |
| measurement.py | GPU 预采样、校验并启动 cuRPQ、进程超时、内存观测 |
| tensor_runtime.py / tensor_worker.py | 张量物理算子、自动机遍历及独立执行进程 |
| reference.py | 有限图集合语义参考执行器 |
| workload.py / experiments.py | 读工作负载、核对答案、收集记录及独立测试组消融 |
| __main__.py / __init__.py | 命令行及包入口 |
| requirements.txt / tests/test_system.py、tests/test_direct_search.py | 依赖与系统集成测试 |

## 方法参考

- Pang 等研究 CRPQ 统一代数和可组合物理规划。[A Unified Query Planning Framework for Conjunctive Regular Path Queries](https://www.vldb.org/pvldb/vol19/p2686-pang.pdf)
- Mulder、Fletcher 与 Yakovets 研究导航查询中约束传播与中间结果控制。[Optimizing navigational graph queries](https://link.springer.com/article/10.1007/s00778-024-00892-7)
- Schwabe 与 Acosta 用软邻接矩阵和可微代价模型搜索连接顺序。[Gradient-Based Join Ordering](https://ijcai.org/proceedings/2026/261)
- Perez 等给出条件化特征调制方法。[FiLM](https://arxiv.org/abs/1709.07871)
- 本项目 cuRPQ 复现版本的文件协议、算子范围及程序入口见[原生 PlanIR v1 文档](../../curpq-plan-ir/docs/PLAN_IR_V1.md)。
- GPU 自动机和复现目标使用 Park、Kim 与 Kim 的 [cuRPQ 论文](https://doi.org/10.1145/3802033)。
