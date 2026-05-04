package engine

import automaton.NFA
import model.VertexState
import optimization._
import optimization.StateControl
import org.apache.spark.graphx._
import scala.collection.mutable
import utils.MessageCounter
import metrics.IterationMetrics
import metrics.DepthHistogram

object LabelIndexEngine {

  @transient private var iterRecorded = false

  def run(
      graph: Graph[Int,String],
      nfa: NFA,
      maxIter:Int
  ): Graph[VertexState,String] = {

    MessageCounter.reset()
    IterationMetrics.reset()
    DepthHistogram.reset()

    val sc = graph.vertices.sparkContext

    /*
     * ===============================
     * Label Index (Transition Matrix)
     * ===============================
     */
    val matrix =
      TransitionMatrix.build(nfa)

    val bcMatrix =
      sc.broadcast(matrix)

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
     * initialize vertex states
     * ===============================
     */
    val initialGraph =
      graph.mapVertices{ (_,_) =>

        val states =
          mutable.Map(startStates.toSeq:_*)

        VertexState(
          states.clone(),
          states.clone()   // 👈 保持和 naive 一致（全量传播）
        )
      }

    val initialMsg =
      mutable.Map[Int,Int]()

    /*
     * ===============================
     * Pregel
     * ===============================
     */
    Pregel(initialGraph,initialMsg,maxIter)(

      /*
       * ===============================
       * Vertex Program（和 naive 一致）
       * ===============================
       */
      (vid,state,msg)=>{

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
                DepthHistogram.record(d)
                changed = true
              }
          }

          if(!changed){
            state
          } else {
            VertexState(
              merged,
              merged.clone()   // 👈 仍然是全量传播
            )
          }

        }

      },

      /*
       * ===============================
       * Send Message（唯一优化点）
       * ===============================
       */
      triplet=>{

        iterRecorded = false

        val states =
          triplet.srcAttr.states   // 👈 注意：用的是 states，不是 frontier

        if(states.isEmpty)
          Iterator.empty
        else{

          val matrix =
            bcMatrix.value

          val labelId =
            matrix.labelMap.getOrElse(
              triplet.attr,
              -1
            )

          if(labelId == -1)
            Iterator.empty
          else{

            val next =
              mutable.Map[Int,Int]()

            states.foreach {

              case (s,d) =>

                val nextStates =
                  matrix.table(s)(labelId)

                nextStates.foreach { ns =>

                  val depth = d + 1

                  if(StateControl.allow(depth)){

                    val closure =
                      nfa.epsilonClosure(Set(ns))

                    closure.foreach { c =>

                      val prev =
                        next.getOrElse(c,Int.MinValue)

                      if(depth > prev)
                        next(c) = depth

                    }

                  }

                }

            }

            if(next.nonEmpty){

              MessageCounter.increment()
              IterationMetrics.message()

              Iterator(
                triplet.dstId -> next
              )

            } else Iterator.empty

          }

        }

      },

      /*
       * ===============================
       * Merge Messages（和 naive 一致）
       * ===============================
       */
      (a,b)=>{

        val result =
          a.clone()

        b.foreach{
          case(k,v)=>

            val prev =
              result.getOrElse(k,Int.MinValue)

            if(v > prev)
              result(k)=v
        }

        result
      }

    )

  }

}