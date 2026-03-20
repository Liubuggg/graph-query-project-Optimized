package optimization

import automaton.NFA
import model.VertexState
import scala.collection.mutable.BitSet

object LazyStart {

  def initialize(
      vid: Long,
      nfa: NFA
  ): VertexState = {

    val startStates =
      BitSet(
        nfa.epsilonClosure(
          Set(nfa.startState)
        ).toSeq:_*
      )

    if(vid == 0)
      VertexState(
        startStates.clone(),
        startStates.clone()
      )
    else
      VertexState(
        BitSet(),
        BitSet()
      )

  }

}