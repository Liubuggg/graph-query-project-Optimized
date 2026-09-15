package engine

import automaton.NFA
import org.apache.spark.graphx.Graph

/**
 * 标准 all-pairs RPQ 的 Delta 版本。
 *
 * 每轮让全部顶点参与分布式边 join，但真正传播的内容只有上一轮新增状态。
 */
object DeltaEngine {
  def run(
      graph: Graph[Int, String],
      nfa: NFA,
      maxIter: Int
  ): GraphXAllPairsResult =
    DistributedJoinAllPairsEngine.run(
      graph = graph,
      nfa = nfa,
      maxIter = maxIter,
      engineName = "delta",
      filterActiveVerticesBeforeJoin = false
    )
}
