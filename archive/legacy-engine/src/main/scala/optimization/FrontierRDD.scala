package optimization

import model.VertexState
import org.apache.spark.graphx._
import org.apache.spark.rdd.RDD

object FrontierRDD {

  def extract(
      graph: Graph[VertexState,String]
  ): RDD[(VertexId,VertexState)] = {

    graph.vertices.filter {
      case (_,state) =>
        state.frontier.nonEmpty
    }

  }

}