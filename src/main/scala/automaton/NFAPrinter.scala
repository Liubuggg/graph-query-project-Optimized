package automaton

object NFAPrinter {

  def print(nfa: NFA): Unit = {

    println("=== NFA ===")

    println("Start state: " + nfa.startState)
    println("Final states: " + nfa.finalStates.mkString(","))

    println("Transitions:")

    for ((state, trans) <- nfa.transitions) {

      for (t <- trans) {

        println(
          s"$state --${t.label}--> ${t.next}"
        )

      }

    }

    println("================")

  }

}