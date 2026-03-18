package optimization

import automaton.NFA

object TransitionMatrix {

  def build(
      nfa: NFA
  ): Map[(Int,String), Set[Int]] = {

    val matrix =
      scala.collection.mutable.Map[(Int,String),Set[Int]]()

    for((state,transitions) <- nfa.transitions){

      transitions.foreach{ t =>

        val key = (state,t.label)

        val next =
          matrix.getOrElse(key,Set())

        matrix(key) =
          next + t.next

      }

    }

    matrix.toMap

  }

}