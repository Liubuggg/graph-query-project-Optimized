# 已选计划与 cuRPQ 的交接契约 v1

从工程根目录执行。生产入口接收一份优化器选定的离散 bundle。两份样例矩阵由 generate.py 固定选择，使用同一生产入口生成计划。图、预算与 GPU 由执行端实例持有。

```bash
python3 -m physical_plan --handoff physical_plan/examples/handoff/q9.matrix.json
python3 -m physical_plan.examples.handoff.generate
python3 -m unittest discover -s physical_plan/tests
```

## 字段与编号

| JSON 字段 | 执行端如何使用 |
|---|---|
| version, format, query_id, plan_id | version=1 沿用 rpq-physical-plan-v1。plan_id 是去掉自身字段后的规范 JSON 的 SHA-256。槽位、方向、缓存选择或返回模式变化会反映在 ID 中。同一计划的重复运行可使用同一 ID，并分别保存记录。|
| source, query_input | source 是输入原文；仅传矩阵时可为 null。query_input 是权威逻辑输入，含标签词表、端口表、常量、结构、共享定义和有序投影。传入原文时重新编译并检查与 X_Q 相符。|
| syntax, conditions | syntax 行按 X_Q 编号。conditions 列出顶层原子及谓词行。按 kind、children、label、endpoints 递归读取表达式；引用节点通过唯一子行指向共享定义，按端点角色实例化。比较用 arguments，节点标签用 subject。|
| operators | 每项 id 为原矩阵活动槽号。components 是语法归属，attributes 逐字段保留 Pi 选择。filters 在该槽结果上执行，早于最终投影。contract 是从同一份决定推导的输入列和算子语义。|
| channels | from/to 为槽号；source_port/target_port 区分输入口。mapping 每项为生产者列→消费者列。kind、completion 保留关系、批次、按键完成、请求完成等约定。相同两个槽之间可以有多条通道。|
| root, dependency_order | root 持有 OUT。拓扑顺序约束依赖；每轮服务调用和批交付分别遵从 FIX 和通道协议。|
| projection, distinct, result | 前两项保留查询头语义。result.columns 与 stages 给出本次返回操作。有序列可重复。rows 返回投影去重后的绑定，count_projected_distinct 统计这些行，count_full_bindings 统计所有公开变量上的不同完整绑定。后者要求根仍能提供全部公开变量。三种模式均先完成所属槽的过滤。|

所有语法行、槽和列均从 0 编号，三个编号空间各自独立。列号统一查询 query_input.port_columns，kind 区分公开变量、常量与私有端口。单个 WALK 融合多个语法构造时，只产生一个执行槽。WALK.roots（位于 contract）给出表达式入口，单个方向使用 attributes.direction，多根依次读取 fused_roots/directions。正向从表达式 start 进入，反向从 end 进入；输出列遵循 attributes.output。分段列表按表达式顺序排列，start_segment 是首先执行的段下标，前缀逆向接续、后缀正向接续，reuse 按段对应。两侧均可扩展而矩阵未指定交替次序时由执行端选择。seed=all 包括零长度匹配需要的种子，verify_pair 用同一输入绑定中的相关端点，禁止拆成两个独立集合。

MAT 的 incoming 通道指定保存哪份关系，mode、keys 与完成协议给出缓存覆盖语义，多个消费者引用同一槽即共享；完整物化没有选定读取键时 read_keys=auto。JOIN 以每个输入口 mapping 的目标列确定该输入实际参与的所有等值匹配；shared_columns 是至少两路共有的列。WCOJ variable_order 独立于最终投影。UNION 按各通道映射对齐列后做集合并。FIX 的 body_slot 是单轮服务提供者，服务边给出 request、response、carry、body_key；按方向保留起始绑定，对新增前沿迭代至空。星闭包含初始恒等点对，正闭包从一轮开始。

## 首次联调数据

两份 .matrix.json 是可重放输入；.plan.json 是解码结果。fixture.json 独立列出共享图和各查询的完整预期行集。Q9 先正向遍历 c/a*，再接续可复用的 b*。CRPQ 物化 a/b，和 c 取并，FIX 用该单轮体求 H，再以 y,x,z 的顺序连接 H、d、e，执行 x≠z，最后投影 x,z 并去重。图中 d(0,4) 有相同 x 但不满足 H(0,4)，因此 (0,7) 不得出现。H(0,0) 的零步产生 (0,2)，不同 y 都可产生 (0,6)，而 (0,0) 必须被过滤。

## 检查与运行

调用 physical_plan.submission.submit(bundle, executor, record_path, expected=rows)。executor 是由对接方实现、预先绑定图及预算的对象。check(plan) 和 run(plan) 各接收整份 JSON。返回对象须含 plan_id 与 status。check 返回 ok 才调用 run；unsupported 附槽位、字段、原因。其余执行状态为 timeout、memory_guard、incorrect、error。成功的 run 返回 execution_seconds、answer 和 actual_plan，可附资源指标、后端版本与执行端计时明细。actual_plan 应由执行端根据实际动作重建，使用本协议的 root、dependency_order、operators、channels、result，额外的跟踪信息可放在旁边。独立槽允许合法重排；只有明确委托为 auto 的属性可由执行端决定。

每次提交以新路径保存完整回包。caller 分开记录导出耗时与后端执行耗时；若传 search_seconds，planning_seconds 为搜索与导出之和。当前本地核验器比较独立预期的完整行集或整数计数。无预期标记 unverified，实际决定不同标记 plan_mismatch，答案不同标记 incorrect。三者均不能成为有效性能样本。适配器自行报告的成功不替代两项核对。
