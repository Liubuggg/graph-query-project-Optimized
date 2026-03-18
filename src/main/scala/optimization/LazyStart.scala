package optimization

import org.apache.spark.graphx._
import automaton.NFA
import model.VertexState
import scala.collection.mutable.BitSet

object LazyStart {

  def initialize(
      graph: Graph[Int,String],
      nfa: NFA,
      ratio: Double
  ): Graph[VertexState,String] = {

    val startStates =
      BitSet(
        nfa.epsilonClosure(
          Set(nfa.startState)
        ).toSeq:_*
      )

    graph.mapVertices { (id,_) =>

      if (math.random < ratio)
        VertexState(startStates.clone())
      else
        VertexState(BitSet())

    }

  }

}