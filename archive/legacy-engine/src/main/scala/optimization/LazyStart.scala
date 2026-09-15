package optimization

import automaton.NFA
import model.VertexState
import scala.collection.mutable

object LazyStart {

  def initialize(
      vid: Long,
      nfa: NFA
  ): VertexState = {

    val startStates =
      nfa.epsilonClosure(Set(nfa.startState))
        .map(s => (s,0))
        .toMap

    if(vid == 0)
      VertexState(
        mutable.Map(startStates.toSeq:_*),
        mutable.Map(startStates.toSeq:_*)
      )
    else
      VertexState(
        mutable.Map(),
        mutable.Map()
      )

  }

}