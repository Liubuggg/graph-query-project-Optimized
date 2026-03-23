package engine

import automaton.NFA
import model._
import org.apache.spark.graphx._
import scala.collection.mutable
import optimization._
import config.Config
import utils.MessageCounter
import metrics.IterationMetrics

object HybridEngine {

  def run(
      graph: Graph[Int,String],
      nfa: NFA
  ): Graph[VertexState,String] = {

    MessageCounter.reset()

    val startStates =
      nfa.epsilonClosure(Set(nfa.startState))
        .map(s => (s,0))
        .toMap

    val g =
      graph.mapVertices{ (_,_) =>
        VertexState(
          mutable.Map(startStates.toSeq:_*),
          mutable.Map(startStates.toSeq:_*)
        )
      }
      .partitionBy(PartitionStrategy.EdgePartition2D)
      .cache()

    val initialMessage =
      Message(mutable.Map())

    Pregel(g, initialMessage, Config.maxIterations)(

      (id,attr,msg) => {

        val merged =
          StateCompression.mergeDepth(
            attr.states,
            msg.states
          )

        val delta =
          DeltaPropagation.deltaDepth(
            merged,
            attr.states
          )

        VertexState(merged,delta)

      },

      triplet => {

        if(triplet.srcAttr.frontier.isEmpty)
          Iterator.empty
        else {

          val nextStates =
            triplet.srcAttr.frontier.flatMap{

              case (s,d) =>

                nfa.transitions
                  .getOrElse(s,Set())
                  .filter(_.label==triplet.attr)
                  .flatMap{ t =>

                    nfa.epsilonClosure(Set(t.next))
                      .map(ns => (ns,d+1))

                  }

            }

          val nextMap =
            mutable.Map(nextStates.toSeq:_*)

          val pruned =
            Pruning.pruneDepth(
              nextMap,
              triplet.dstAttr.states
            )

          if(pruned.nonEmpty){

            MessageCounter.increment()

            Iterator(
              triplet.dstId ->
              Message(pruned)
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

  }

}