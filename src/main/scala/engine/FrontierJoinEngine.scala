package engine

import automaton.NFA
import model.VertexState
import optimization._
import optimization.StateControl
import org.apache.spark.graphx._
import org.apache.spark.rdd.RDD
import scala.collection.mutable
import utils.MessageCounter
import metrics.IterationMetrics
import metrics.DepthHistogram
import metrics.FrontierStatistics

object FrontierEngine {

  def run(
      graph: Graph[Int,String],
      nfa: NFA,
      maxIter: Int
  ): Graph[VertexState,String] = {

    MessageCounter.reset()
    IterationMetrics.reset()
    DepthHistogram.reset()
    FrontierStatistics.reset()

    val sc = graph.vertices.sparkContext

    /*
     * ===============================
     * compile NFA transitions
     * ===============================
     */
    val nfaTable =
      NFAPrecompiler.compile(nfa)

    val transitionMap =
      nfaTable
        .groupBy { case ((src,_),_) => src }
        .map { case (src, group) =>
          src ->
            group.map {
              case ((_,label),next) =>
                (label,next)
            }.toArray
        }

    val bcTransitions =
      sc.broadcast(transitionMap)

    /*
     * ===============================
     * epsilon closure
     * ===============================
     */
    val epsilonCache =
      EpsilonCache.build(nfa)

    val bcClosure =
      sc.broadcast(epsilonCache)

    /*
     * ===============================
     * edge index (src -> edges)
     * ===============================
     */
    val outEdges: Map[VertexId, Array[(String,VertexId)]] =
      graph.edges
        .map(e => (e.srcId,(e.attr,e.dstId)))
        .groupByKey()
        .mapValues(_.toArray)
        .collect()
        .toMap

    val bcOutEdges =
      sc.broadcast(outEdges)

    /*
     * ===============================
     * start states
     * ===============================
     */
    val startStates =
      epsilonCache
        .getOrElse(nfa.startState,Set(nfa.startState))
        .map(s => (s,0))
        .toMap

    /*
     * ===============================
     * initialize vertex state
     * ===============================
     */
    var graphState: Graph[VertexState,String] =
      graph.mapVertices{ (_,_) =>
        val states =
          mutable.Map(startStates.toSeq:_*)
        VertexState(
          states.clone(),
          states.clone()
        )
      }

    var iter = 0
    var activeMessages: Long = 1

    while(iter < maxIter && activeMessages > 0){

      IterationMetrics.nextIteration()

      /*
       * ===============================
       * extract frontier
       * ===============================
       */
      val frontier =
        graphState.vertices
          .filter(_._2.frontier.nonEmpty)

      // Frontier统计
      frontier.foreachPartition{ iter =>
        iter.foreach{ _ =>
          FrontierStatistics.record()
        }
      }

      val frontierSize = frontier.count()
      FrontierStatistics.nextIteration()

      if(frontierSize == 0){
        activeMessages = 0
      }else{

        /*
         * ===============================
         * expand frontier
         * ===============================
         */
        val messages: RDD[(VertexId,mutable.Map[Int,Int])] =
          frontier.flatMap{
            case (vid,state) =>

              val results =
                mutable.ArrayBuffer[
                  (VertexId,mutable.Map[Int,Int])
                ]()

              val transitions = bcTransitions.value
              val closure = bcClosure.value
              val edges = bcOutEdges.value.getOrElse(vid,null)

              if(edges != null){

                state.frontier.foreach{
                  case (s,d) =>

                    transitions.get(s).foreach{
                      arr =>

                        arr.foreach{
                          case (label,nextStates) =>

                            edges.foreach{
                              case (edgeLabel,dstId) =>

                                if(edgeLabel == label){

                                  val next =
                                    mutable.Map[Int,Int]()

                                  nextStates.foreach{ ns =>

                                    val depth = d + 1

                                    if(StateControl.allow(depth)){

                                      val cl =
                                        closure.getOrElse(ns,Set(ns))

                                      cl.foreach{ c =>

                                        val prev =
                                          next.getOrElse(
                                            c,
                                            Int.MinValue
                                          )

                                        if(depth > prev)
                                          next(c) = depth
                                      }
                                    }
                                  }

                                  if(next.nonEmpty){
                                    results += ((dstId,next))
                                  }
                                }
                            }
                        }
                    }
                }
              }

              results
          }

        /*
         * ===============================
         * ✅ 正确统计 message（Driver）
         * ===============================
         */
        val messageCount = messages.count()

        activeMessages = messageCount

        var i = 0L
        while(i < messageCount){
          MessageCounter.increment()
          IterationMetrics.message()
          i += 1
        }

        /*
         * ===============================
         * merge messages
         * ===============================
         */
        val mergedMessages =
          messages.reduceByKey{
            (a,b) =>
              val r = a.clone()
              b.foreach{
                case (k,v) =>
                  val prev =
                    r.getOrElse(k,Int.MinValue)
                  if(v > prev)
                    r(k) = v
              }
              r
          }

        /*
         * ===============================
         * update vertices
         * ===============================
         */
        val newVertices =
          graphState.vertices
            .leftOuterJoin(mergedMessages)
            .mapValues{
              case (state,msgOpt) =>

                msgOpt match {

                  case None =>
                    VertexState(
                      state.states,
                      mutable.Map.empty
                    )

                  case Some(msg) =>

                    IterationMetrics.active()

                    val merged =
                      StateCompression.mergeDepth(
                        state.states,
                        msg
                      )

                    val delta =
                      DeltaPropagation
                        .deltaDepthAllowDeeper(
                          merged,
                          state.states
                        )

                    VertexState(
                      merged,
                      delta
                    )
                }
            }

        /*
         * ===============================
         * DepthHistogram
         * ===============================
         */
        val depthRDD =
          newVertices.flatMap {
            case (_, vs) =>
              vs.frontier.values
          }

        val depthCounts =
          depthRDD
            .map(d => (d, 1))
            .reduceByKey(_ + _)
            .collect()

        depthCounts.foreach{
          case (d, c) =>
            var j = 0
            while(j < c){
              DepthHistogram.record(d)
              j += 1
            }
        }

        graphState =
          Graph(newVertices, graph.edges)
      }

      iter += 1
    }

    graphState
  }
}