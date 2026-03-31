package optimization

import automaton.NFA

object EpsilonCache {

  def build(nfa:NFA): Map[Int,Set[Int]] = {

    val states =
      (nfa.transitions.keys ++
        nfa.transitions.values.flatMap(_.map(_.next)))
        .toSet +
        nfa.startState

    states.map{s =>

      val closure =
        nfa.epsilonClosure(Set(s))

      s -> closure

    }.toMap

  }

}