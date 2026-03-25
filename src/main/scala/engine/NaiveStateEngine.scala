package engine

import automaton.NFA
import model.VertexState
import org.apache.spark.graphx._
import scala.collection.mutable
import utils.MessageCounter
import metrics.IterationMetrics
import metrics.FrontierStatistics
import metrics.DepthHistogram

object NaiveStateEngine {

  def run(
      graph: Graph[Int,String],
      nfa: NFA,
      maxIter:Int
  ): Graph[VertexState,String] = {

    MessageCounter.reset()
    IterationMetrics.reset()
    FrontierStatistics.reset()
    DepthHistogram.reset()

    var iterRecorded = false

    val startStates =
      nfa.epsilonClosure(Set(nfa.startState))
        .map(s => (s,0)).toMap

    val initialGraph =
      graph.mapVertices{(_,_) =>

        val states =
          mutable.Map(startStates.toSeq:_*)

        VertexState(states.clone(), states.clone())
      }

    val initialMsg =
      mutable.Map[Int,Int]()

    Pregel(initialGraph,initialMsg,maxIter)(

      (vid,state,msg)=>{

        if(msg.isEmpty) state
        else{

          if(!iterRecorded){
            IterationMetrics.nextIteration()
            FrontierStatistics.nextIteration()
            iterRecorded = true
          }

          IterationMetrics.active()
          FrontierStatistics.record()

          val merged =
            state.states.clone()

          msg.foreach{
            case(k,v)=>

              val prev =
                merged.getOrElse(k,Int.MaxValue)

              if(v < prev)
                merged(k)=v

              DepthHistogram.record(v)
          }

          val delta =
            mutable.Map[Int,Int]()

          merged.foreach{
            case(k,v)=>
              if(!state.states.contains(k))
                delta(k)=v
          }

          VertexState(merged,delta)

        }

      },

      triplet=>{

        val frontier =
          triplet.srcAttr.frontier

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

                    val closure=
                      nfa.epsilonClosure(Set(t.next))

                    closure.foreach{ns=>

                      val prev=
                        next.getOrElse(ns,Int.MaxValue)

                      if(depth<prev)
                        next(ns)=depth
                    }

                  }

                }

              }

          }

          if(next.nonEmpty){

            MessageCounter.increment()
            IterationMetrics.message()

            Iterator(triplet.dstId->next)

          } else Iterator.empty

        }

      },

      (a,b)=>{

        val result=a.clone()

        b.foreach{
          case(k,v)=>

            val prev=
              result.getOrElse(k,Int.MaxValue)

            if(v<prev)
              result(k)=v
        }

        result

      }

    )

  }

}