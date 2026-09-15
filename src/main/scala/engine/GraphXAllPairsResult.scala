package engine

import model.AllPairsVertexState
import org.apache.spark.graphx.Graph

/** 所有已迁移 GraphX 引擎共用的迭代统计。 */
case class GraphXIterationMetric(
    iteration: Int,
    newProductStates: Long,
    activeVertices: Long,
    maxDepth: Int
)

/** 所有已迁移 GraphX 引擎共用的标准 all-pairs 返回结构。 */
case class GraphXAllPairsResult(
    engineName: String,
    graph: Graph[AllPairsVertexState, String],
    iterations: Seq[GraphXIterationMetric],
    converged: Boolean,
    executionTimeMs: Long
)

