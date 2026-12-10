# 离散物理计划解码器

从仓库根目录运行，使用 Python 3.10+ 标准库。

```sh
python3 -m physical_plan prediction.json > plan.json
python3 -m unittest discover -s physical_plan/tests -v
```

Python 调用为 `from physical_plan import decode_plan`，
随后调用 `decode_plan(query, M, Pi, catalog, capabilities=None)`。
query 可以是查询文本或上一阶段输出的符号/数字 X_Q。
CLI 的 JSON 对象使用同名字段 query、M、Pi、catalog，另可给出 capabilities。
最小的可直接运行的文件内容如下（查询 a 的行依次为 a、OUT）。

```json
{
  "query": "a",
  "M": [[1,0,0,0,0,0],[1,0,0,0,0,0],[0,1,0,0,0,0]],
  "catalog": {
    "slots":{"0":{"output":[[0,1]],"direction":["forward","reverse"],"seed":["all"],"access":["enumerate"],"required":[[]]}},
    "edges":[]
  },
  "Pi": {
    "slots":{"0":{"output":[1],"direction":[0,1],"seed":[1],"access":[1],"required":[1]}},
    "edges":[]
  }
}
```

该输入解出从右端进入的 WALK，按原查询顺序输出两个端点。

## 模型与解码器的接口

- 所有槽、查询行及端口列从零编号。给定 m 个查询行，M 的行数决定 k = len(M) − m。每行 k+5 列。上方为 [B,0]，下方为 [A,T]，类型列固定为 WALK、FIX、JOIN、UNION、MAT。
- catalog 是模型与解码器共用的属性词表，须在产生预测前固定。每个槽的每个属性各有一个有序候选列表。Pi.slots 使用同形的二值向量选出每个字段的值。空槽可以省略，若提供词表则对应位须全部为零。不同算子所需字段不同，同一槽词表可用 null 表示该字段不适用。
- catalog.edges 是可选通道的有序列表，Pi.edges 为同长度的多选位。一个槽对之间的多条通道可以同时选中，各自占用独立的目标输入口。A 只记录该槽对是否连接。编号无须按执行先后分配。
- 通道字段包括 from、to、source_port、target_port、kind、mapping、completion。mapping 的每项为 [生产者列号,消费者列号]。服务箭头从提供者指向调用者。FIX 的 correlated_body_call 保留 request、body_key、response、carry。每轮反馈由 FIX 内部驱动。
- 每个槽的 output 都是过滤、最终投影之前的绑定列。WALK 指定 direction、seed、access、required；FIX 指定 seed，一轮体由服务边决定，星号或加号从归属行继承；MAT 指定 mode（full/keyed）及 keys；JOIN 指定 implementation（binary/wcoj/candidate_verify），WCOJ 还指定 variable_order；UNION 各支映射后的模式一致。额外的局部转移、访问顺序、索引、覆盖域或完成协议等属性按所选值保存在计划中。
- 可选 capabilities 是调用方提供的能力名称列表。当前核对算子名，以及 WALK 的方向和访问方式、MAT 的模式及 JOIN 的实现，例如 WALK.forward、WALK.verify_pair、JOIN.wcoj。后端特有的扩展协议需要由后端核验。
- 返回值保留原 X_Q、活动算子和语法行归属、槽属性、逐条通道、局部过滤及最终有序投影。dependency_order 是提供者的拓扑次序；调用、流水交付、闭包迭代遵循通道协议。共享结果在多个通道中引用同一槽。
- 输入契约为已离散的决定。非法位、遗漏归属、悬空槽、不可满足的提供者依赖、属性位冲突及已知接口不相容会报 ValueError。结构检查和局部绑定检查不能证明任意跨作用域改写的查询等价性。该 JSON 是研究计划图；提交 GPU 前还需要对具体 cuRPQ 版本做后端翻译与能力验证。

测试中的 paper_plan 为书面稿第 5 章同一查询构造三套独立选择，可用于核对槽编号、检查候选属性布局，以及对照逐轮闭包与整体遍历的区别。

### 绑定与协议校验

解码前检查 X_Q 的词表、节点与端口类型、矩阵尺寸、语法依赖、构造端点及投影/比较位置。
连接键依据上游实现的查询成分追踪。UNION 的分支保持逻辑起终点方向；
FIX 调用必须传入本轮入口、携带起点并返回下一轮前沿。反向 FIX 交换两端角色。
WALK 融合需要相通的遍历成分；节点标签可以在全顶点种子上绑定节点。
过滤常量使用 X_Q 的字面值。

v1 使用 result 源端口。通道 kind 支持 relation、batch、index、seed、candidate、
verifier、correlated_body_call；completion 支持 complete、batch、per_key、per_request、
both_union_branches_done_for_request。种子名称为 all、upstream、constant、node_label、
frontier。候选验证连接需要候选来源和点对验证服务。新增协议时应同时扩充词表及契约。

## 训练、搜索和执行

系统入口为 `python -m physical_plan.optimizer`。数据格式、后端选择、实验口径、文件分工和运行命令见 [优化器使用说明](optimizer/README.md)。

## cuRPQ 计划交接

使用 `python3 -m physical_plan --handoff selected.matrix.json` 导出已经选定的物理计划。
[协议字段、调用契约与两份可重放输入](examples/handoff/README.md) 随工程提供。
