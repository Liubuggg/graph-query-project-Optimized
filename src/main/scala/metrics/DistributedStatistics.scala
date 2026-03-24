package metrics

import model.VertexState
import org.apache.spark.graphx._

case class DistStat(
  pathCount:Long,
  totalDepth:Long,
  maxDepth:Int,
  totalStates:Long,
  maxStates:Int,
  vertexCount:Long
)

object DistributedStatistics {

  def compute(
      graph: Graph[VertexState,String]
  ): DistStat = {

    graph.vertices.map{

      case (_,state)=>

        val depths =
          state.states.values

        val pathCount =
          depths.size

        val totalDepth =
          depths.sum

        val maxDepth =
          if(depths.isEmpty) 0
          else depths.max

        val states =
          state.states.size

        DistStat(
          pathCount,
          totalDepth,
          maxDepth,
          states,
          states,
          1
        )

    }.reduce{

      (a,b)=>

        DistStat(

          a.pathCount + b.pathCount,

          a.totalDepth + b.totalDepth,

          math.max(a.maxDepth,b.maxDepth),

          a.totalStates + b.totalStates,

          math.max(a.maxStates,b.maxStates),

          a.vertexCount + b.vertexCount

        )

    }

  }

}