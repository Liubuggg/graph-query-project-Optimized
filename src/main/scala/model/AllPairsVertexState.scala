package model

import org.apache.spark.graphx.VertexId

/**
 * 标准 all-pairs RPQ 在一个图顶点上的乘积状态。
 *
 * key = (路径起点, NFA 状态)，value = 首次到达该状态的最短边数。
 * frontier 只保存本轮新发现的状态，避免带环图重复传播。
 */
case class AllPairsVertexState(
    states: Map[(VertexId, Int), Int],
    frontier: Map[(VertexId, Int), Int]
)

