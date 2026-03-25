package engine
import automaton.NFA
import model.VertexState
import optimization._
import org.apache.spark.graphx._
import scala.collection.mutable
import utils.MessageCounter
import metrics.IterationMetrics
import metrics.DepthStatistics
import metrics.DepthHistogram

object HybridEngine {
  def run(
      graph: Graph[Int,String],
      nfa: NFA,
      maxIter:Int
  ): Graph[VertexState,String] = {
    MessageCounter.reset()
    IterationMetrics.reset()
    var iterRecorded = false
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

          // ================== 修复点 ==================
          val newState = VertexState(merged, delta)
          newState.states.values.foreach(
            DepthHistogram.record
          )
          // ===========================================

          newState
        }
      },
      triplet=>{
        val frontier =
          if(triplet.srcAttr.frontier.nonEmpty)
            triplet.srcAttr.frontier
          else
            triplet.srcAttr.states
        if(frontier.isEmpty)
          Iterator.empty
        else{
          iterRecorded = false
          val next =
            mutable.Map[Int,Int]()
          frontier.foreach{
            case(s,d)=>
              nfa.transitions.get(s).foreach{
                _.foreach{t=>
                  if(t.label==triplet.attr){
                    val depth=d+1
                    val closure =
                      nfa.epsilonClosure(Set(t.next))
                    closure.foreach{ns=>
                      val prev =
                        next.getOrElse(ns,Int.MaxValue)
                      if(depth<prev)
                        next(ns)=depth
                    }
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
            Iterator(triplet.dstId -> pruned)
          } else Iterator.empty
        }
      },
      (a,b)=>{
        val result = a.clone()
        b.foreach{
          case(k,v)=>
            val prev =
              result.getOrElse(k,Int.MaxValue)
            if(v<prev)
              result(k)=v
        }
        result
      }
    )
  }
}