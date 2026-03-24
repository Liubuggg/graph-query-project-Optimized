package engine

import automaton.NFA
import model.VertexState
import optimization._
import org.apache.spark.graphx._
import scala.collection.mutable
import utils.MessageCounter
import metrics.IterationMetrics
import metrics.DepthStatistics

object OptimizedEngine {

  def run(
      graph: Graph[Int,String],
      nfa: NFA,
      maxIter:Int
  ): Graph[VertexState,String] = {

    MessageCounter.reset()
    IterationMetrics.reset()

    var iterRecorded = false

    val sc =
      graph.vertices.sparkContext

    /** ---------- Transition Matrix ---------- */

    val matrix =
      TransitionMatrix.build(nfa)

    val bcMatrix =
      sc.broadcast(matrix)

    /** ---------- Edge Label Index ---------- */

    val labelIndex =
      EdgeLabelIndex.build(graph)

    val bcLabelIndex =
      sc.broadcast(labelIndex)

    /** ---------- start states ---------- */

    val startStates =
      nfa.epsilonClosure(Set(nfa.startState))
        .map(s => (s,0)).toMap

    val initialGraph =
      graph.mapVertices{(_,_) =>

        val states =
          mutable.Map(startStates.toSeq:_*)

        VertexState(
          states.clone(),
          states.clone()
        )

      }

    val initialMsg =
      mutable.Map[Int,Int]()

    Pregel(initialGraph,initialMsg,maxIter)(

      /** ---------------- Vertex Program ---------------- */

      (vid,state,msg)=>{

        if(msg.isEmpty) state
        else{

          if(!iterRecorded){
            IterationMetrics.nextIteration()
            iterRecorded = true
          }

          IterationMetrics.active()

          val merged =
            StateCompression.mergeDepth(
              state.states,
              msg
            )

          val delta =
            DeltaPropagation.deltaDepthAllowDeeper(
              merged,
              state.states
            )

          merged.values.foreach(
            DepthStatistics.record(d)
          )

          VertexState(merged,delta)

        }

      },

      /** ---------------- Send Message ---------------- */

      triplet=>{

        /** ⭐ Active Vertex Filtering */

        if(!ActiveVertexFilter.active(triplet.srcAttr))
          Iterator.empty
        else{

          val frontier =
            triplet.srcAttr.frontier

          if(frontier.isEmpty)
            Iterator.empty
          else{

            iterRecorded = false

            val matrix =
              bcMatrix.value

            val labelId =
              matrix.labelMap
                .getOrElse(triplet.attr,-1)

            if(labelId == -1)
              Iterator.empty
            else{

              val next =
                mutable.Map[Int,Int]()

              frontier.foreach{

                case(s,d)=>

                  val nextStates =
                    matrix.table(s)(labelId)

                  nextStates.foreach{ns=>

                    val depth = d + 1

                    /** ---------- 防止路径爆炸 ---------- */

                    if(StateControl.allow(depth)){

                      val closure =
                        nfa.epsilonClosure(Set(ns))

                      closure.foreach{c=>

                        val prev =
                          next.getOrElse(c,Int.MaxValue)

                        if(depth < prev)
                          next(c) = depth

                      }

                    }

                  }

              }

              val pruned =
                Pruning.pruneDepth(
                  next,
                  triplet.dstAttr.states
                )

              if(pruned.nonEmpty){

                MessageCounter.increment()
                IterationMetrics.message()

                Iterator(
                  triplet.dstId -> pruned
                )

              } else Iterator.empty

            }

          }

        }

      },

      /** ---------------- Merge Message ---------------- */

      (a,b)=>{

        val result =
          a.clone()

        b.foreach{
          case(k,v)=>

            val prev =
              result.getOrElse(k,Int.MaxValue)

            if(v < prev)
              result(k) = v
        }

        result

      }

    )

  }

}