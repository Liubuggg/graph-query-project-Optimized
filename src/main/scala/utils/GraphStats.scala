package utils

import org.apache.spark.graphx.Graph

/**
 * 图统计信息工具
 *
 * 用于实验 log 输出
 */
object GraphStats {

  def printGraphStats(
      graph: Graph[_, _]
  ): Unit = {

    val vertices =
      graph.vertices.count()

    val edges =
      graph.edges.count()

    println("Vertices: " + vertices)
    println("Edges: " + edges)

  }

}