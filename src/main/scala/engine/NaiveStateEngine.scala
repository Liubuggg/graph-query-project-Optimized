package engine

import automaton.NFA
import model.VertexState
import optimization.StateControl
import org.apache.spark.graphx._
import scala.collection.mutable
import utils.MessageCounter
import metrics.IterationMetrics
import metrics.DepthHistogram

object NaiveStateEngine {

  @transient private var iterRecorded = false

  def run(
      graph: Graph[Int,String],
      nfa: NFA,
      maxIter:Int
  ): Graph[VertexState,String] = {

    MessageCounter.reset()
    IterationMetrics.reset()
    DepthHistogram.reset()

    /*
     * ===============================
     * start states
     * ===============================
     */
    val startStates =
      nfa.epsilonClosure(Set(nfa.startState))
        .map(s => (s,0))
        .toMap

    /*
     * ===============================
     * initialize graph vertex states
     * ===============================
     */
    val initialGraph =
      graph.mapVertices { (_,_) =>

        val states =
          mutable.Map(startStates.toSeq:_*)

        VertexState(
          states.clone(),
          states.clone()
        )

      }

    val initialMsg =
      mutable.Map[Int,Int]()

    /*
     * ===============================
     * Pregel iteration
     * ===============================
     */

    Pregel(initialGraph, initialMsg, maxIter)(

      /*
       * =================================
       * Vertex Program
       * =================================
       */
      (vid,state,msg) => {

        if(msg.isEmpty) {
          state
        } else {

          if(!iterRecorded){
            IterationMetrics.nextIteration()
            iterRecorded = true
          }

          IterationMetrics.active()

          val merged =
            state.states.clone()

          var changed = false

          msg.foreach {
            case (s,d) =>

              val prev =
                merged.getOrElse(s,Int.MinValue)

              if(d > prev){
                merged(s) = d
                DepthHistogram.record(d)   // ⭐ 只在新增时记录
                changed = true
              }
          }

          if(!changed){
            state
          } else {
            VertexState(
              merged,
              merged.clone()
            )
          }

        }

      },

      /*
       * =================================
       * Send Message
       * =================================
       */
      triplet => {

        iterRecorded = false

        val states =
          triplet.srcAttr.states

        if(states.isEmpty)
          Iterator.empty
        else{

          val next =
            mutable.Map[Int,Int]()

          states.foreach {

            case (s,d) =>

              nfa.transitions.get(s) match {

                case Some(transList) =>

                  transList.foreach { t =>

                    if(t.label == triplet.attr){

                      val depth = d + 1

                      if(StateControl.allow(depth)){

                        val closure =
                          nfa.epsilonClosure(Set(t.next))

                        closure.foreach { ns =>

                          val prev =
                            next.getOrElse(ns,Int.MinValue)

                          if(depth > prev)
                            next(ns) = depth

                        }

                      }

                    }

                  }

                case None =>

              }

          }

          if(next.nonEmpty){

            MessageCounter.increment()
            IterationMetrics.message()

            Iterator(
              triplet.dstId -> next
            )

          } else {
            Iterator.empty
          }

        }

      },

      /*
       * =================================
       * Merge Messages
       * =================================
       */
      (a,b) => {

        val result =
          a.clone()

        b.foreach {
          case (k,v) =>

            val prev =
              result.getOrElse(k,Int.MinValue)

            if(v > prev)
              result(k) = v
        }

        result

      }

    )

  }

}