package engine

import automaton.NFA
import model._
import org.apache.spark.graphx._
import org.apache.spark.rdd.RDD
import scala.collection.mutable.BitSet
import metrics.IterationMetrics
import utils.MessageCounter
import org.apache.spark.HashPartitioner

object FrontierEngine {

  def run(
      graph: Graph[Int,String],
      nfa: NFA,
      maxIter: Int
  ): Graph[VertexState,String] = {

    val sc = graph.vertices.sparkContext

    val startStates =
      BitSet(nfa.epsilonClosure(Set(nfa.startState)).toSeq:_*)

    var g =
      graph.mapVertices{ (_,_) =>
        VertexState(startStates.clone(), startStates.clone())
      }.cache()

    /** adjacency index (避免 groupByKey) */
    val edges =
      g.edges
        .map(e => (e.srcId,(e.dstId,e.attr)))
        .partitionBy(new HashPartitioner(64))
        .persist()

    for(iter <- 1 to maxIter){

      val beforeMsg = MessageCounter.get()

      val frontier =
        g.vertices
          .filter{ case (_,v) => v.frontier.nonEmpty }

      val frontierCount = frontier.count()

      if(frontierCount == 0)
        return g

      val messages: RDD[(VertexId,BitSet)] =
        frontier
          .join(edges)
          .flatMap{

            case (_, (state,(dst,label))) =>

              state.frontier.flatMap{ s =>

                nfa.transitions
                  .getOrElse(s,Set())
                  .filter(_.label == label)
                  .map{ t =>

                    MessageCounter.add(1)

                    (dst, BitSet(t.next))

                  }

              }

          }

      val merged =
        messages.reduceByKey(_ | _)

      val newVerts =
        g.vertices.leftJoin(merged){

          case (_,oldState,Some(msg)) =>

            val delta =
              msg.diff(oldState.states)

            if(delta.nonEmpty){

              val ns =
                oldState.states | delta

              VertexState(ns,delta)

            } else {

              VertexState(oldState.states,BitSet())

            }

          case (_,oldState,None) =>

            VertexState(oldState.states,BitSet())

        }

      g =
        Graph(newVerts,g.edges).cache()

      val active =
        g.vertices
          .filter{case (_,v)=>v.frontier.nonEmpty}
          .count()

      val afterMsg =
        MessageCounter.get()

      IterationMetrics.record(
        iter,
        afterMsg-beforeMsg,
        active
      )

    }

    g
  }

}