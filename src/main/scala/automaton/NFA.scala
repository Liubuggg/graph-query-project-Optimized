package automaton

case class Transition(
  label: String,
  next: Int
)

case class NFA(

  startState: Int,

  finalStates: Set[Int],

  transitions: Map[Int, Set[Transition]]

) {

  /**
   * ε-closure
   * 计算一组状态通过 ε 转移能够到达的所有状态
   */
  def epsilonClosure(states: Set[Int]): Set[Int] = {

    var closure = states

    var changed = true

    while (changed) {

      changed = false

      for {

        s <- closure

        trans <- transitions.getOrElse(s, Set())

        if trans.label == "ε"

      } {

        if (!closure.contains(trans.next)) {

          closure += trans.next

          changed = true

        }

      }

    }

    closure

  }

}