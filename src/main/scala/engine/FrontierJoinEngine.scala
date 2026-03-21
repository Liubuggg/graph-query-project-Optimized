package engine

import automaton.NFA
import model._
import org.apache.spark.graphx._
import org.apache.spark.rdd.RDD
import scala.collection.mutable.BitSet
import metrics.IterationMetrics
import utils.MessageCounter

object FrontierEngine {

  def run(
      graph: Graph[Int,String],
      nfa: NFA,
      maxIter: Int
  ): Graph[VertexState,String] = {

    /** start state + ε closure */
    val startStates =
      BitSet(nfa.epsilonClosure(Set(nfa.startState)).toSeq:_*)

    /** initialize vertex state */
    var g =
      graph.mapVertices{ (_,_) =>
        VertexState(startStates.clone(), startStates.clone())
      }.cache()

    /** adjacency list */
    val edges =
      g.edges
        .map(e => (e.srcId,(e.dstId,e.attr)))
        .groupByKey()
        .persist()

    for(iter <- 1 to maxIter){

      val beforeMsg = MessageCounter.get()

      /** frontier vertices */
      val frontier =
        g.vertices.filter{ case (_,v) => v.frontier.nonEmpty }

      val frontierCount = frontier.count()

      if(frontierCount == 0){
        println(s"Converged at iteration $iter")
        return g
      }

      /** message generation */
      val messages: RDD[(VertexId,BitSet)] =
        frontier
          .join(edges)
          .flatMap {

            case (_, (state, adj)) =>

              adj.flatMap { case (dst,label) =>

                /** compute next states */
                val nextStates =
                  state.frontier.flatMap { s =>

                    nfa.transitions
                      .getOrElse(s,Set())
                      .filter(_.label == label)
                      .flatMap { t =>
                        nfa.epsilonClosure(Set(t.next))
                      }

                  }

                if(nextStates.nonEmpty){

                  MessageCounter.add(1)

                  Iterator(
                    dst -> BitSet(nextStates.toSeq:_*)
                  )

                } else Iterator.empty

              }

          }

      /** merge messages */
      val merged =
        messages.reduceByKey(_ | _)

      /** update vertex state */
      val newVerts =
        g.vertices.leftJoin(merged){

          case (_,oldState,Some(msg)) =>

            /** new states discovered */
            val delta =
              msg.diff(oldState.states)

            if(delta.nonEmpty){

              val newStates =
                oldState.states | delta

              VertexState(newStates,delta)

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

      println(
        s"Iteration $iter | messages=${afterMsg-beforeMsg} | active=$active"
      )

    }

    g
  }

}