package optimization

import org.apache.spark.graphx._
import org.apache.spark.rdd.RDD

object EdgeLabelIndex {

  def build(
      graph: Graph[Int,String]
  ): Map[String,RDD[(VertexId,VertexId)]] = {

    val labels =
      graph.edges
        .map(_.attr)
        .distinct()
        .collect()

    labels.map{ label =>

      val edges =
        graph.edges
          .filter(_.attr == label)
          .map(e => (e.srcId,e.dstId))
          .cache()

      label -> edges

    }.toMap

  }

}