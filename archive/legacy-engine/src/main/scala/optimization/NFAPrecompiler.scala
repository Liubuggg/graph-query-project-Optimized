package optimization

import automaton.NFA

object NFAPrecompiler {

  def compile(nfa: NFA): Map[(Int,String), Set[Int]] = {

    val table =
      scala.collection.mutable.Map[(Int,String),Set[Int]]()

    nfa.transitions.foreach { case (src, ts) =>

      ts.foreach { t =>

        val key =
          (src, t.label)

        val value =
          nfa.epsilonClosure(Set(t.next))

        val old =
          table.getOrElse(key, Set())

        table.update(
          key,
          old ++ value
        )

      }

    }

    table.toMap

  }

}