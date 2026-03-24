package optimization

import automaton.NFA
import automaton.Transition

import scala.collection.mutable

object TransitionMatrix {

  case class Matrix(
      table: Array[Array[Array[Int]]],
      labelMap: Map[String,Int]
  )

  def build(nfa: NFA): Matrix = {

    val labels =
      nfa.transitions
        .values
        .flatten
        .map(_.label)
        .filter(_ != "ε")
        .toSet
        .toArray
        .sorted

    val labelMap =
      labels.zipWithIndex.toMap

    val maxState =
      (nfa.transitions.keys ++
       nfa.transitions.values.flatten.map(_.next)).max + 1

    val table =
      Array.fill(maxState)(
        Array.fill(labels.length)(
          Array.empty[Int]
        )
      )

    val buffer =
      Array.fill(maxState)(
        Array.fill(labels.length)(
          mutable.ArrayBuffer[Int]()
        )
      )

    nfa.transitions.foreach {

      case (src, trans) =>

        trans.foreach { t =>

          if(t.label != "ε"){

            val lid =
              labelMap(t.label)

            buffer(src)(lid) += t.next

          }

        }

    }

    for{
      s <- buffer.indices
      l <- buffer(s).indices
    }{
      table(s)(l) =
        buffer(s)(l).toArray
    }

    Matrix(table,labelMap)

  }

}