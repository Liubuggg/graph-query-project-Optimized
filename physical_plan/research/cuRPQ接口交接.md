# cuRPQ 完整研究任务接口交接

研究侧主入口为 `physical_plan/research/backend.py:make_task`。输出 task.json 同时包含固定查询布局、硬矩阵、经验证的物理程序和原生入口适配信息。原生 `native` 为 null 时，`unsupported` 给出具体原因，完整 program 仍保留。

当前适配依据本地 `curpq-native-atom-boundaries` 提交 a165624f256a99048db10c1f02a705188eb2d543。已有五份可执行 CRPQ PlanIR 位于 `fixtures/forum_planir/`。小图上的投影结果均为 x={1,2}，已经通过原生解析及 CPU 核心检查，GPU 上仍需确认。

## 原生入口已适配的范围

支持常规独立 RPQ 的 forward、reverse、符合入口限制的 start-middle、loop-cache、left-first-pipeline，以及单次 WCOJ 的 CRPQ 原子方向、变量顺序、部分跨原子有向路径与完整物化复用。对自环、常量、关联访问、投影计数等组合会逐项检查，不能忠实执行时保留完整任务并拒绝原生降低。

候选点对验证和对角线入口另外采用原生命令协议。目前缺少充分的实际执行记录，采集器保留诊断状态，无法据此生成正式性能标签。

## 2026-12-04 逐项核查

本次核查以本地 a165624 的原生解析器和两个程序入口为准。原生 v1 可以接收长 segment 链。当前研究适配器只导出它能忠实表达的组合，不能把适配器的限制算成 cuRPQ 缺少底层算子。独立 RPQ 的左段物化后驱动右段已有专门入口。一般相关绑定、递归和中间关系的消费仍需统一调度。

| 任务 | 当前代码可复用的部分 | 请执行器补充的接口 |
|---|---|---|
| 完整 DAG 任务 | v1 已有计划解析、语义检查、关闭方向启发式及运行记录 | 为本文 check/run 文件协议接上实际调度器。先接受原生正控，逐项实现后返回对应能力 |
| 内部变量保留 | v2 已有 branch-step 的 retain 和完整绑定传播。每步 GPU 求点对，主机扩展并做最后的分支连接 | 接收单个融合 WALK 的 retained_ports。在相应片段边界保存变量，对每条绑定保持端点关联，支持输出及上游等值约束。若只支持拆成多个 GPU 步骤，check 应说明这种物理差异 |
| WCOJ 后继续遍历 | v1 有 GPU WCOJ；独立 RPQ 有 candidate-driver，可按完整点对验证并返回源点 | 将 WCOJ 任意输出列交给下一 WALK。双端验证按同一行的完整点对筛选，并保留后续 WALK 所需的列 |
| 闭包 | 自动机已能执行星号与加号 | 接受显式 FIX 及循环体子程序，分别兑现 precomputed_body 和 frontier_body 的调用与缓存约定 |
| 结果与计时 | v2 分支后端已有显式 project。v1 collect 提供原始结果；研究侧可做 DISTINCT 投影 | v1 普通路径增加原生投影去重计数、统一的计时边界以及独立启停 CPU 校验的开关。返回实际执行的访问方式、受限容量或 OOM 原因 |
| 分批共享与按键缓存 | 当前三矩阵能指明完整物化和完整缓存读取，交付方式由生产者推导 | 每条消费边独立选批次或按键标记完成仍涉及研究侧编码的扩展。两端先确定可表达的字段，再接执行器 |

本地源码依据见 [原生 v1 协议](../../curpq-native-atom-boundaries/docs/PLAN_IR_V1.md)、[v2 分支协议](../../curpq-native-atom-boundaries/docs/PLAN_IR_V2_BRANCH_REFERENCE.md)、[RPQ 参数和 CPU 校验开关](../../curpq-native-atom-boundaries/src/cuda/gpu_main.cu)、[CRPQ 的主机分支与 GPU WCOJ 分派](../../curpq-native-atom-boundaries/src/cuda/crpq_main.cu)。C++ 的 uint32 顶点编号和每个顶点只保存一个节点标签的约束见 [图加载器](../../curpq-native-atom-boundaries/src/graph.cpp)。同一标签重复出现可用；一个顶点有多个不同标签且查询依赖节点标签时，研究侧拒绝原生执行。

## 可直接交接的输入与预期答案

在项目根目录运行下面的命令即可生成五个条件确定的任务。命令只使用 CPU。每个目录有 task.json、oracle.json 和 expected.tsv，原生正控额外带 plan.tsv。snapshot.json 指向本地文件；在另一台机器上重新生成这套输入可以取得正确路径。

```bash
python -m physical_plan.research.handoff acceptance
```

| 子目录 | 应观察到的执行 | 期望 |
|---|---|---|
| native-wcoj | 常规 WCOJ，对完整绑定按查询输出投影去重 | (1,9) |
| join-verify-extend | 先连 a、b，再用 WCOJ 给出的同一对 (z,x) 核验 c，保留 x、z，从 z 扩展 d | (1,9)。图中另有两条满足单端条件的干扰边 |
| fused-witness | 一次融合遍历保留 a/b 中间变量 y | 四条不同的 (x,y,z) 绑定 |
| closure-frontier | 从当前前沿调用 a/b 循环体，逐轮去重，含零步 | 18 个点对，包括需两轮才到达的 (1,13) |
| closure-materialized | 先完整物化 a/b，再基于此关系求闭包 | 同样的 18 个点对，两份 actual_program 的访问和物化记录应有区别 |

正控 task 带有可直接提供给原生程序的 v1 请求。其余四份保留完整 program，当前研究适配器没有可忠实执行的原生请求。后端可以先实现 check，对无法执行的任务返回 unsupported。支持某项后，使用现有研究侧入口逐项验证，例如：

```bash
python -m physical_plan.research run --task acceptance/join-verify-extend/task.json --snapshot acceptance/snapshot.json --oracle acceptance/join-verify-extend/oracle.json --family join-verify-extend --whole-executable /path/to/executor --out run-join-verify
```

## 需要扩展的执行能力

1. 完整程序 DAG 的调度与类型检查。依照 program 中的 operator、inputs、components、entry、schema、variable_order、materialize 等字段执行，保留相关绑定。查询布局和推导接口一起传入。
2. 绑定驱动 WALK。支持单端绑定、双端点逐对验证、方向、绑定输出关联、逻辑自环、必要内部变量保留。批次合并相同起点时必须保留其对应的上游记录。
3. JOIN 与 WALK 交替。WCOJ 可以消费前序中间关系，结果继续驱动 WALK，也可再进入下一次 WCOJ。支持查询要求的完整变量顺序和 DISTINCT 输出。
4. 显式闭包程序。支持整体自动机、先计算循环体关系再闭包、逐前沿调用循环体程序。每个闭包维护本作用域的前沿、已访问状态、反馈与零步答案。内部关系子计划的输出必须和外层递归接口对接。
5. 关系并集、恒等关系、常量、节点条件、相等与不等、独立合取以及必要输出投影。嵌套分支和递归的内部变量不能与外部变量混同。
6. 缓存与物化。支持完整关系复用，以及后续扩展的按键缓存、覆盖域和完成状态。只有已有完整性依据的键才能被当作完整答案读取。
7. 公平测量。统一 RPQ/CRPQ 的内置 CPU 校验开关或提供一致阶段计时。记录实际生效的预算、峰值工作区、物化有效载荷和实际执行程序。超时需说明观察截止时刻，显存不足需与内部容量失败区分。

## 完整任务进程协议

研究侧已实现 `whole_task.py`。后端可提供一个命令行程序，依次接受下列两个调用。

```text
executor check --task task.json --context context.json --reply check-reply.json --rows rows.tsv
executor run   --task task.json --context context.json --reply run-reply.json   --rows rows.tsv
```

context 包含 format=three-matrix-context-v1、paths、graph_id、deadline_s、budget_gib、gpu_uuid、backend_class。路径指向图和辅助文件。check 应完整验证算子、相关绑定、闭包、资源预算和输出能力，任何不支持的组合在此返回 unsupported。

两个 reply 均为 JSON，包含下面字段。

```json
{
  "format": "three-matrix-reply-v1",
  "plan_id": "与 task 相同",
  "graph_id": "与 context 相同",
  "engine_build": "准确的提交及构建标识",
  "backend_class": "curpq-native-gpu",
  "status": "ok",
  "enforced_budget_gib": null
}
```

run 成功时额外返回 `actual_program` 与 `result_count`，可选非负整数 `peak_workspace_bytes`、`materialized_payload_bytes`。actual_program 使用 task.program 的同一字段语义，需从实际执行过程生成。研究侧比较其规范哈希并核对结果。预算非空时后端必须执行该预算，并在 reply 中准确确认。

collect 模式的 rows.tsv 为输出列顺序对应的整数行，按元组升序、完整 DISTINCT。count 为该去重投影关系的计数。实际流行数必须等于 result_count。多条路径到达同一绑定只贡献一条结果。

status 可为 ok、unsupported、timeout、oom、error、incorrect。提前返回 timeout 无法证明已运行满 deadline，当前研究侧将其排除。进程运行超时由研究侧终止并记录删失标签。错误程序、错误答案、缺失执行证据或 reference 后端不能生成 GPU 训练标签。

后端写 reply 时使用临时文件与原子替换，stdout/stderr 用于诊断。研究侧在每次 attempt 中保存所有文件，便于核对。若需要调整协议，应同时更新 whole_task.py、相关测试与本文件中的版本。

## GPU 验收顺序

先验证五份论坛 PlanIR 的完整结果，再验证正反向、自环、零步、嵌套可选与闭包、跨原子方向、双端点相关性、多阶段 JOIN/WALK、资源失败。确认实际程序与提交程序一致后，测量相同结果口径下的计时和资源指标，最后开始正式标签采集。
