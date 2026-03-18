package engine

import automaton.NFA
import model._
import org.apache.spark.graphx._
import config.Config
import utils.MessageCounter

import scala.collection.mutable.BitSet

object NaiveStateEngine {

  def run(
      graph: Graph[Int, String],
      nfa: NFA
  ): Graph[VertexState, String] = {

    MessageCounter.reset()

    /** 初始化 */
    val initState =
      BitSet(nfa.epsilonClosure(Set(nfa.startState)).toSeq: _*)

    val g =
      graph.mapVertices {
        (id, _) =>
          VertexState(initState.clone())
      }

    val result =
      Pregel(
        g,
       Message(BitSet()),
        Config.maxIterations
      )(

        /** Vertex Program */
        (id, attr, msg) => {

          val merged =
            attr.states.clone()

          merged ++= msg.states

          VertexState(merged)
        },

        /** Send Message */
        triplet => {

          val nextStates =
            triplet.srcAttr.states.flatMap { s =>
              nfa.transitions
                .getOrElse(s, Set())
                .filter(_.label == triplet.attr)
                .flatMap { t =>
                  nfa.epsilonClosure(Set(t.next))
                }
            }.toSet

          /** ✅ 核心：只传播新增状态 */
          val dstStates = triplet.dstAttr.states

          val newStates =
            nextStates.filterNot(dstStates.contains)

          if (newStates.nonEmpty) {

            MessageCounter.add(1)

            Iterator(
              (
                triplet.dstId,
                Message(BitSet(newStates.toSeq:_*))
              )
            )

          } else {
            Iterator.empty
          }
        },

        /** Merge */
        (a, b) =>
          Message(a.states ++ b.states)
      )

    result
  }
}