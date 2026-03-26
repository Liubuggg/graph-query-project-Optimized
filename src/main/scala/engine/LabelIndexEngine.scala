package engine

import automaton.NFA
import model.VertexState
import optimization._
import org.apache.spark.graphx._
import org.apache.spark.rdd.RDD
import scala.collection.mutable
import utils.MessageCounter
import metrics.IterationMetrics
import metrics.DepthStatistics

object LabelIndexEngine {

  def run(
      graph: Graph[Int,String],
      nfa: NFA,
      maxIter:Int
  ): Graph[VertexState,String] = {

    MessageCounter.reset()
    IterationMetrics.reset()

    val sc = graph.vertices.sparkContext

    val matrix =
      TransitionMatrix.build(nfa)

    val labelIndex =
      EdgeLabelIndex.build(graph)

    val startStates =
      nfa.epsilonClosure(Set(nfa.startState))
        .map(s => (s,0)).toMap

    var stateGraph =
      graph.mapVertices{(_,_) =>

        val states =
          mutable.Map(startStates.toSeq:_*)

        VertexState(states.clone(),states.clone())

      }

    for(iter <- 1 to maxIter){

      IterationMetrics.nextIteration()

      val stateRDD =
        stateGraph.vertices

      val messageRDDs =

        labelIndex.flatMap{

          case(label,edgesRDD)=>

            val labelId =
              matrix.labelMap.getOrElse(label,-1)

            if(labelId == -1)
              None
            else{

              val joined =
                edgesRDD.join(stateRDD)

              Some(

                joined.flatMap{

                  case(src,(dst,srcState))=>

                    val frontier =
                      srcState.frontier

                    if(frontier.isEmpty)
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

                      if(next.nonEmpty){

                        MessageCounter.increment()

                        Iterator(dst -> next)

                      } else Iterator.empty

                    }

                }

              )

            }

        }

      if(messageRDDs.isEmpty)
        return stateGraph

      val messages =
        messageRDDs.reduce(_ union _)

      val msgRDD =
        messages.reduceByKey{

          (a,b)=>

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

        }.cache()

      // ---------- Early Stop ----------
      if(msgRDD.isEmpty()){
        println("Converged at iteration " + iter)
        return stateGraph
      }

      IterationMetrics.message()

      val newVertices =
        stateGraph.vertices.leftJoin(msgRDD){

          (vid,state,msg)=>

            msg match{

              case None => state

              case Some(m)=>{

                IterationMetrics.active()

                val merged =
                  StateCompression.mergeDepth(
                    state.states,
                    m
                  )

                val delta =
                  DeltaPropagation.deltaDepthAllowDeeper(
                    merged,
                    state.states
                  )

                val newState =
                  VertexState(merged,delta)

                DepthStatistics.recordFrontier(newState)

                newState

              }

            }

        }

      stateGraph =
        Graph(newVertices,graph.edges)

    }

    stateGraph

  }

}