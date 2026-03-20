package engine

import automaton.NFA
import model._
import org.apache.spark.graphx._
import scala.collection.mutable.BitSet
import optimization._
import config.Config
import utils.Metrics
import metrics.IterationMetrics

object OptimizedEngine {

  def run(
      graph: Graph[Int,String],
      nfa: NFA,
      useCompression:Boolean,
      usePruning:Boolean,
      useMsgOpt:Boolean
  ): Graph[VertexState,String] = {

    Metrics.init(graph.vertices.sparkContext)

    val startStates =
         BitSet(nfa.epsilonClosure(Set(nfa.startState)).toSeq:_*)

    val g =
      graph.mapVertices{ (_,_) =>
        VertexState(startStates.clone(), startStates.clone())
      }
      .partitionBy(PartitionStrategy.EdgePartition2D)
      .cache()

    val initialMessage =
      Message(BitSet())

    var iter = 0

    Pregel(g, initialMessage, Config.maxIterations)(

      (id,attr,msg) => {

        val oldStates = attr.states

        val merged =
          StateCompression.merge(attr.states,msg.states)

        val delta =
          msg.states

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

          val nextStates =
            frontier.flatMap{ s =>

              nfa.transitions
                .getOrElse(s,Set())
                .filter(_.label==triplet.attr)
                .flatMap{ t =>
                  nfa.epsilonClosure(Set(t.next))
                }

            }

          if(nextStates.isEmpty)
            Iterator.empty
          else {

            val nextBS =
              BitSet(nextStates.toSeq:_*)

            val pruned =
              if(usePruning)
                Pruning.prune(nextBS,triplet.dstAttr.states)
              else nextBS

            if(pruned.nonEmpty){

              Metrics.messageCount.add(1)

              Iterator(
                triplet.dstId ->
                Message(pruned)
              )

            } else Iterator.empty

          }

        }

      },

      (a,b) => {
        Message(a.states | b.states)
      }


    )

  }

}