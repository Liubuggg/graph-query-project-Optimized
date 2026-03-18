package automaton

import query._

object NFAConstructor {

  private var stateId = 0

  private def newState(): Int = {
    val id = stateId
    stateId += 1
    id
  }

  def build(regex: Regex): NFA = {

    stateId = 0

    val (start, end, transitions) = buildFragment(regex)

    NFA(
      startState = start,
      finalStates = Set(end),
      transitions = transitions
    )

  }

  private def buildFragment(
      regex: Regex
  ): (Int, Int, Map[Int, Set[Transition]]) = regex match {

    case Label(v) =>

      val s = newState()
      val e = newState()

      (
        s,
        e,
        Map(
          s -> Set(Transition(v, e))
        )
      )

    case Concat(a, b) =>

      val (s1, e1, t1) = buildFragment(a)
      val (s2, e2, t2) = buildFragment(b)

      val connect =
        Map(e1 -> Set(Transition("ε", s2)))

      (s1, e2, merge(t1, t2, connect))

    case Union(a, b) =>

      val s = newState()
      val e = newState()

      val (s1, e1, t1) = buildFragment(a)
      val (s2, e2, t2) = buildFragment(b)

      val extra =
        Map(
          s -> Set(
            Transition("ε", s1),
            Transition("ε", s2)
          ),
          e1 -> Set(Transition("ε", e)),
          e2 -> Set(Transition("ε", e))
        )

      (s, e, merge(t1, t2, extra))

    case Star(x) =>

      val s = newState()
      val e = newState()

      val (sx, ex, tx) = buildFragment(x)

      val extra =
        Map(
          s -> Set(
            Transition("ε", sx),
            Transition("ε", e)
          ),
          ex -> Set(
            Transition("ε", sx),
            Transition("ε", e)
          )
        )

      (s, e, merge(tx, extra))

    case Plus(x) =>

      val (s1, e1, t1) = buildFragment(x)

      val extra =
        Map(
          e1 -> Set(
            Transition("ε", s1)
          )
        )

      (s1, e1, merge(t1, extra))

    case Optional(x) =>

      val s = newState()
      val e = newState()

      val (sx, ex, tx) = buildFragment(x)

      val extra =
        Map(
          s -> Set(
            Transition("ε", sx),
            Transition("ε", e)
          ),
          ex -> Set(
            Transition("ε", e)
          )
        )

      (s, e, merge(tx, extra))

  }

  /**
   * 合并 transition maps
   */
  private def merge(
      maps: Map[Int, Set[Transition]]*
  ): Map[Int, Set[Transition]] = {

    val grouped =
      maps
        .flatMap(_.toSeq)
        .groupBy(_._1)

    grouped.map { case (k, v) =>
      val transitions =
        v.flatMap(_._2).toSet

      (k, transitions)
    }.toMap

  }

}