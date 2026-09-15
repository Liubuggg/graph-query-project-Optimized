package utils

import org.apache.spark.graphx._
import org.apache.spark.sql.SparkSession

/**
 * 图加载工具
 *
 * 支持：
 * 1 labeled 图
 */
object GraphLoader {
  def loadEdges(path: String): Seq[(Long, Long, String)] = {
    scala.io.Source.fromFile(path)
      .getLines()
      .map(_.trim)
      .filter(line => line.nonEmpty && !line.startsWith("#"))
      .map { line =>
        val parts = line.split("\\s+")
        if (parts.length < 3) {
          throw new IllegalArgumentException(
            s"labeled 图的每行必须是 src dst label，非法行：$line"
          )
        }
        val src = parts(0).toLong
        val dst = parts(1).toLong
        val label = parts(2)
        (src, dst, label)
      }
      .toSeq
  }

  def loadGraph(
      spark: SparkSession,
      path: String,
      mode: String
  ): Graph[Int, String] = {

    require(
      mode.equalsIgnoreCase("labeled"),
      s"当前项目只接受 labeled 三列图数据，收到 mode=$mode"
    )

    val sc = spark.sparkContext

    val edges = sc.textFile(path)
      .map(_.trim)
      .filter(line => line.nonEmpty && !line.startsWith("#"))
      .map { line =>

        val parts = line.split("\\s+")
        // 本项目只读取显式标签；无标签图必须在外部预处理为三列格式。
        if (parts.length < 3) {
          throw new IllegalArgumentException(
            s"labeled 图的每行必须是 src dst label，非法行：$line"
          )
        }

        val src = parts(0).toLong
        val dst = parts(1).toLong
        val label = parts(2)

        Edge(src, dst, label)

      }

    val graph =
      Graph.fromEdges(edges, 0)

    /** GraphX partition optimization */
    val partitionedGraph =
      graph.partitionBy(
        PartitionStrategy.EdgePartition2D
      ).cache()

    partitionedGraph.vertices.count()
    partitionedGraph.edges.count()

    partitionedGraph

  }

}
