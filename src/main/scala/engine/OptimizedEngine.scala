package engine

import automaton.NFA
import model.VertexState
import optimization._
import org.apache.spark.graphx._
import scala.collection.mutable

object OptimizedEngine {

  def run(
      graph: Graph[Int, String],
      nfa: NFA,
      maxIter: Int
  ): Graph[VertexState, String] = {

    val sc = graph.vertices.sparkContext

    /*
     -----------------------------------------
     Build Transition Matrix
     -----------------------------------------
     */

    val transitionMatrix =
      TransitionMatrix.build(nfa)

    val bcMatrix =
      sc.broadcast(transitionMatrix)

    /*
     -----------------------------------------
     Build Edge Label Index
     -----------------------------------------
     */

    val labelIndex =
      EdgeLabelIndex.build(graph)

    /*
     -----------------------------------------
     Initialize Vertex States
     -----------------------------------------
     */

    val startState =
      nfa.startState

    val initialGraph =
      graph.mapVertices { case (_, _) =>

        val states =
          mutable.Map[Int, Int](startState -> 0)

        VertexState(
          states = states.clone(),
          frontier = states.clone()
        )

      }

    /*
     -----------------------------------------
     Initial Message
     -----------------------------------------
     */

    val initialMsg =
      mutable.Map[Int, Int]()

    /*
     -----------------------------------------
     Pregel Iteration
     -----------------------------------------
     */

    val result =
      Pregel(
        initialGraph,
        initialMsg,
        maxIter
      )(

        /*
         Vertex Program
         */

        (vid, state, msg) => {

          if (msg.isEmpty) {

            state

          } else {

            val newStates =
              StateCompression.mergeDepth(
                state.states,
                msg
              )

            val newFrontier =
              DeltaPropagation.deltaDepth(
                newStates,
                state.states
              )

            VertexState(
              states = newStates,
              frontier = newFrontier
            )

          }

        },

        /*
         Send Message
         */

        triplet => {

          val matrix =
            bcMatrix.value

          val srcStates =
            triplet.srcAttr.frontier

          if (srcStates.isEmpty) {

            Iterator.empty

          } else {

            val messages =
              mutable.Map[Int, Int]()

            srcStates.foreach { case (state, depth) =>

              val key =
                (state, triplet.attr)

              matrix.get(key).foreach { nextStates =>

                nextStates.foreach { next =>

                  val newDepth =
                    depth + 1

                  val prev =
                    messages.getOrElse(next, Int.MaxValue)

                  if (newDepth < prev) {
                    messages(next) = newDepth
                  }

                }

              }

            }

            if (messages.nonEmpty) {

              Iterator(
                (
                  triplet.dstId,
                  messages
                )
              )

            } else {

              Iterator.empty

            }

          }

        },

        /*
         Merge Message
         */

        (a, b) => {

          val result =
            mutable.Map[Int, Int]()

          a.foreach { case (k, v) =>
            result(k) = v
          }

          b.foreach { case (k, v) =>

            val prev =
              result.getOrElse(k, Int.MaxValue)

            if (v < prev) {
              result(k) = v
            }

          }

          result

        }

      )

    result

  }

}