package utils

import org.apache.spark.graphx._
import org.apache.spark.sql.SparkSession

/**
 * 图加载工具
 *
 * 支持：
 * 1 labeled 图
 * 2 unlabeled 图（自动生成伪标签）
 */
object GraphLoader {
  def loadEdges(path: String): Seq[(Long, Long, String)] = {
    scala.io.Source.fromFile(path)
      .getLines()
      .filter(_.nonEmpty)
      .map { line =>
        val parts = line.split("\\s+")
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

    val sc = spark.sparkContext

    val edges = sc.textFile(path)
      .filter(line => !line.startsWith("#") && line.trim.nonEmpty)
      .map { line =>

        val parts = line.split("\\s+")

        val src = parts(0).toLong
        val dst = parts(1).toLong

        val label =
          if (mode == "labeled") {

            parts(2)

          } else {

            ((src + dst) % 5).toInt match {

              case 0 => "a"
              case 1 => "b"
              case 2 => "b"
              case 3 => "d"
              case 4 => "e"

            }

          }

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