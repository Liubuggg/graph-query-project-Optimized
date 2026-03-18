package engine

import automaton.NFA
import model._
import org.apache.spark.graphx._
import config.Config
import utils.MessageCounter
import optimization._

import scala.collection.mutable.BitSet

object OptimizedEngine {

  def run(
      graph: Graph[Int,String],
      nfa: NFA,
      useCompression:Boolean,
      usePruning:Boolean,
      useMsgOpt:Boolean
  ): Graph[VertexState,String] = {

    MessageCounter.reset()

    /** build transition matrix (major optimization) */
    val transitionMatrix =
      TransitionMatrix.build(nfa)

    /** start states */
    val startStates =
      BitSet(
        nfa.epsilonClosure(
          Set(nfa.startState)
        ).toSeq:_*
      )

    /** initialize vertices */
    val g =
      graph.mapVertices { (id,_) =>
        VertexState(startStates.clone())
      }

    /** graph partition optimization */
    val optimizedGraph =
      g.partitionBy(
        PartitionStrategy.EdgePartition2D
      ).cache()

    val initialMessage =
      Message(BitSet())

    val result =
      Pregel(
        optimizedGraph,
        initialMessage,
        Config.maxIterations
      )(

        /** vertex program */
        (id,attr,msg) => {

          val merged =
            if(useCompression)
              StateCompression.merge(attr.states,msg.states)
            else {
              val m = attr.states.clone()
              m ++= msg.states
              m
            }

          VertexState(merged)

        },

        /** send message */
        triplet => {

          val srcState =
            triplet.srcAttr

          /** frontier filtering */
          if(!FrontierManager.isActive(srcState))
            Iterator.empty
          else {

            val srcStates =
              srcState.states

            val label =
              triplet.attr

            /** transition lookup (O(1) instead of scan) */
            val nextStates =
              srcStates.flatMap{ s =>

                transitionMatrix
                  .getOrElse((s,label),Set())
                  .flatMap{ next =>
                    nfa.epsilonClosure(Set(next))
                  }

              }

            if(nextStates.isEmpty)
              Iterator.empty
            else {

              val nextBS =
                BitSet(nextStates.toSeq:_*)

              /** delta propagation */
              val newStates =
                if(usePruning)
                  Pruning.prune(
                    nextBS,
                    triplet.dstAttr.states
                  )
                else
                  nextBS

              if(newStates.isEmpty)
                Iterator.empty
              else {

                /** message optimization */
                if(useMsgOpt &&
                   !MessageOptimizer.shouldSend(newStates))
                  Iterator.empty
                else {

                  MessageCounter.add(1)

                  Iterator(
                    (
                      triplet.dstId,
                      Message(newStates)
                    )
                  )

                }

              }

            }

          }

        },

        /** merge message */
        (a,b) => {

          val merged =
            if(useCompression)
              StateCompression.merge(a.states,b.states)
            else {
              val m = a.states.clone()
              m ++= b.states
              m
            }

          Message(merged)

        }

      )

    result

  }

}