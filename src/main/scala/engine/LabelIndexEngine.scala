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
    ===============================
    NFA transition
    ===============================
     */

    val matrix =
      TransitionMatrix.build(nfa)

    val epsilonCache =
      EpsilonCache.build(nfa)

    val bcMatrix =
      sc.broadcast(matrix)

    /*
    ===============================
    initial states
    ===============================
     */

    val startStates =
      epsilonCache
        .getOrElse(nfa.startState, Set(nfa.startState))
        .map(s => (s,0))
        .toMap

    val initialGraph =
      graph.mapVertices{(_,_) =>

        val states =
          mutable.Map(startStates.toSeq:_*)

        VertexState(states.clone(),states.clone())

      }

    val initialMsg =
      mutable.Map[Int,Int]()

    /*
    ===============================
    Pregel
    ===============================
     */

    Pregel(initialGraph,initialMsg,maxIter)(

      (vid,state,msg)=>{

        if(msg.isEmpty) state
        else{

          if(!iterRecorded){
            IterationMetrics.nextIteration()
            iterRecorded=true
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

          delta.values.foreach(DepthHistogram.record)

          VertexState(merged,delta)

        }

      },

      triplet=>{

        val frontier =
          triplet.srcAttr.frontier

        if(frontier.isEmpty)
          Iterator.empty
        else{

          iterRecorded=false

          val matrix =
            bcMatrix.value

          val label =
            triplet.attr

          val labelId =
            matrix.labelMap
              .getOrElse(label,-1)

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

                  val depth = d+1

                  if(StateControl.allow(depth)){

                    val closure =
                      epsilonCache.getOrElse(ns, Set(ns))

                    closure.foreach{c=>

                      val prev =
                        next.getOrElse(c,Int.MinValue)

                      if(depth > prev)
                        next(c)=depth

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
                triplet.dstId -> mutable.Map(pruned.toSeq:_*)
              )

            } else Iterator.empty

          }

        }

      },

      (a,b)=>{

        val result =
          mutable.Map[Int,Int]()

        a.foreach{
          case(k,v)=> result(k)=v
        }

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