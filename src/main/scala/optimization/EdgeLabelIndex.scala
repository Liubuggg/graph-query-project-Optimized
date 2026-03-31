package optimization

import org.apache.spark.graphx._
import org.apache.spark.rdd.RDD

object EdgeLabelIndex {

  def build(
      graph: Graph[Int,String]
  ): Map[String,RDD[(VertexId,VertexId)]] = {

    val edges = graph.edges.cache()

    val labels =
      edges
        .map(_.attr)
        .distinct()
        .collect()

    labels.map{ label =>

      val labelEdges =
        edges
          .filter(_.attr == label)
          .map(e => (e.srcId,e.dstId))
          .cache()

      label -> labelEdges

    }.toMap

  }

}