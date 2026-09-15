package engine

import automaton.NFA
import org.apache.spark.graphx.Graph

/**
 * 标准 all-pairs RPQ 的 Frontier 版本。
 *
 * 在 Delta 传播基础上，先过滤 frontier 为空的顶点，再与分布式邻接边 join。
 */
object FrontierEngine {
  def run(
      graph: Graph[Int, String],
      nfa: NFA,
      maxIter: Int
  ): GraphXAllPairsResult =
    DistributedJoinAllPairsEngine.run(
      graph = graph,
      nfa = nfa,
      maxIter = maxIter,
      engineName = "frontier",
      filterActiveVerticesBeforeJoin = true
    )
}

