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

object HybridEngine {

  def run(
      graph: Graph[Int,String],
      nfa: NFA,
      maxIter:Int
  ): Graph[VertexState,String] = {

    MessageCounter.reset()
    IterationMetrics.reset()
    DepthHistogram.reset()

    @transient var iterRecorded = false

    val sc = graph.vertices.sparkContext

    val matrix =
      TransitionMatrix.build(nfa)

    val epsilonCache =
      EpsilonCache.build(nfa)

    val bcMatrix =
      sc.broadcast(matrix)

    val startStates =
      epsilonCache
        .getOrElse(nfa.startState, Set(nfa.startState))
        .map(s => (s,0))
        .toMap

    val initialGraph =
      graph.mapVertices{ (_,_) =>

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

      // vprog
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

          delta.values.foreach(
            DepthHistogram.record
          )

          VertexState(
            merged,
            delta
          )

        }

      },

      // sendMsg
      triplet=>{

        val frontier =
          triplet.srcAttr.frontier

        if(frontier.isEmpty)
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

            frontier.foreach{

              case(s,d)=>

                matrix.table(s)(labelId)
                  .foreach{ ns =>

                    val depth = d + 1

                    if(StateControl.allow(depth)){

                      val closure =
                        epsilonCache.getOrElse(ns,Set(ns))

                      closure.foreach{ c =>

                        val prev =
                          next.getOrElse(c,Int.MinValue)

                        if(depth > prev)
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

      },

      // mergeMsg
      (a,b)=>{

        val result =
          a.clone()

        b.foreach{
          case(k,v)=>

            val prev =
              result.getOrElse(
                k,
                Int.MinValue
              )

            if(v > prev)
              result(k) = v

        }

        result

      }

    )

  }

}