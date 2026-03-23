package engine

import automaton.NFA
import model._
import org.apache.spark.graphx._
import scala.collection.mutable
import optimization._
import utils.MessageCounter
import metrics.IterationMetrics

object FrontierEngine {

  def run(
      graph: Graph[Int,String],
      nfa: NFA,
      maxIter:Int
  ): Graph[VertexState,String] = {

    MessageCounter.reset()

    val startStates =
      nfa.epsilonClosure(Set(nfa.startState))
        .map(s => (s,0))
        .toMap

    var g =
      graph.mapVertices{ (_,_) =>
        VertexState(
          mutable.Map(startStates.toSeq:_*),
          mutable.Map(startStates.toSeq:_*)
        )
      }.cache()

    val edges =
      g.edges
        .map(e => (e.srcId,(e.dstId,e.attr)))
        .groupByKey()

    for(iter <- 1 to maxIter){

      val frontier =
        FrontierRDD.extract(g).cache()

      val activeVertices =
        frontier.count()

      if(activeVertices == 0){

        IterationMetrics.record(
          iter,
          MessageCounter.get(),
          0
        )

        frontier.unpersist()

        return g
      }

      val messages =
        frontier
          .join(edges)
          .flatMap{

            case (_, (state,adj)) =>

              adj.flatMap{

                case (dst,label) =>

                  state.frontier.flatMap{

                    case (s,d) =>

                      nfa.transitions
                        .getOrElse(s,Set())
                        .filter(_.label==label)
                        .flatMap{ t =>

                          nfa.epsilonClosure(Set(t.next))
                            .map{ ns =>

                              MessageCounter.increment()

                              (dst,(ns,d+1))

                            }

                        }

                  }

              }

          }

      frontier.unpersist()

      val merged =
        messages
          .groupByKey()
          .mapValues(v =>
            mutable.Map(v.toSeq:_*)
          )

      val newVerts =
        g.vertices.leftJoin(merged){

          case (_,oldState,Some(msg)) =>

            val delta =
              DeltaPropagation.deltaDepth(
                msg,
                oldState.states
              )

            val ns =
              StateCompression.mergeDepth(
                oldState.states,
                delta
              )

            VertexState(ns,delta)

          case (_,oldState,None) =>

            VertexState(oldState.states,mutable.Map())

        }

      g = Graph(newVerts,g.edges).cache()

      IterationMetrics.record(
        iter,
        MessageCounter.get(),
        activeVertices
      )

    }

    g
  }

}