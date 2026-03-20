package engine

import automaton.NFA
import model._
import org.apache.spark.graphx._
import scala.collection.mutable.BitSet
import utils.Metrics

object NaiveStateEngine {

  def run(
      graph: Graph[Int,String],
      nfa: NFA,
      maxIter:Int
  ): Graph[VertexState,String] = {

    Metrics.init(graph.vertices.sparkContext)

    val startStates =
         BitSet(nfa.epsilonClosure(Set(nfa.startState)).toSeq:_*)

    val g =
      graph.mapVertices{ (_,_) =>
        VertexState(startStates.clone(), startStates.clone())
      }

    val initialMessage =
      Message(BitSet())

    Pregel(g, initialMessage, maxIter)(

      (id, attr, msg) => {

        val merged = attr.states.clone()
        merged ++= msg.states

        val delta = msg.states

        VertexState(merged, delta)

      },

      triplet => {

        val frontier =
          if(triplet.srcAttr.frontier.nonEmpty)
              triplet.srcAttr.frontier
          else
              triplet.srcAttr.states

        if(frontier.isEmpty)
          Iterator.empty
        else {

          val nextStates =
            frontier.flatMap{ s =>

              nfa.transitions
                .getOrElse(s,Set())
                .filter(_.label == triplet.attr)
                .flatMap{ t =>
                  nfa.epsilonClosure(Set(t.next))
                }

            }

          val newStates =
            nextStates.filterNot(
              triplet.dstAttr.states.contains
            )

          if(newStates.nonEmpty){

            Metrics.messageCount.add(1)

            Iterator(
              triplet.dstId ->
              Message(BitSet(newStates.toSeq:_*))
            )

          } else Iterator.empty

        }

      },

      (a,b) => {
        Message(a.states | b.states)
      }

    )

  }

}