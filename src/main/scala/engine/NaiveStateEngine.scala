package engine

import automaton.NFA
import model._
import org.apache.spark.graphx._
import scala.collection.mutable
import utils.MessageCounter
import config.Config
import optimization.DeltaPropagation
import metrics.IterationMetrics

object NaiveStateEngine {

  def run(
      graph: Graph[Int,String],
      nfa: NFA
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

    val initialMessage =
      Message(mutable.Map())

    val result =
      Pregel(g, initialMessage, Config.maxIterations)(

        (id,attr,msg) => {

          val merged =
            attr.states.clone()

          msg.states.foreach{
            case (s,d) =>
              if(!merged.contains(s) || merged(s) > d)
                merged(s) = d
          }

          val delta =
            DeltaPropagation.deltaDepth(
              merged,
              attr.states
            )

          VertexState(merged,delta)

        },

        triplet => {

          val frontier =
            if(triplet.srcAttr.frontier.nonEmpty)
              triplet.srcAttr.frontier
            else
              triplet.srcAttr.states

          if(frontier.isEmpty)
            Iterator.empty
          else {

            val next =
              frontier.flatMap{

                case (s,d) =>

                  nfa.transitions
                    .getOrElse(s,Set())
                    .filter(_.label==triplet.attr)
                    .flatMap{ t =>

                      nfa.epsilonClosure(Set(t.next))
                        .map(ns => (ns,d+1))

                    }

              }

            if(next.nonEmpty){

              MessageCounter.increment()

              Iterator(
                triplet.dstId ->
                Message(mutable.Map(next.toSeq:_*))
              )

            } else Iterator.empty

          }

        },

        (a,b) => {

          b.states.foreach{
            case (k,v) =>
              if(!a.states.contains(k) || a.states(k)>v)
                a.states(k)=v
          }

          a

        }

      )

    result

  }

}