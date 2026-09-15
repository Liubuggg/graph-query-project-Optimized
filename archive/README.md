# 历史代码与本科实验归档

本目录保存已经退出当前执行主线的源码、脚本和实验产物。归档内容不会被
`sbt` 编译，也不能与当前标准 all-pairs RPQ 结果直接比较。

- `async-prototype/`：基于本机线程和模拟网络的旧异步原型，不保存路径起点。
- `graphframes/`：旧 GraphFrames/DataFrame 入口，采用旧状态和深度语义。
- `legacy-engine/`：旧 `VertexState`、旧优化辅助类、旧统计器和手写查询基线。
- `undergraduate-results/`：本科阶段日志、Excel、绘图脚本、图片和旧运行脚本。

如需引用本科实验，请明确标注其属于迁移前统计口径。除非重新执行语义对齐，
不要把归档中的 `Match vertices`、`Messages`、`Total states` 或深度数据与当前
`Result pairs`、`New product states` 混合比较。
