package engine.async

import automaton.NFA
import utils.GraphLoader
import utils.MessageCounter
import metrics.DepthHistogram
import optimization.StateControl

import scala.collection.mutable

object AsyncRPQEngine {

  case class State(v: Long, q: Int, depth: Int)

  val NUM_WORKERS = 4

  def run(
      graphPath: String,
      nfa: NFA
  ): Unit = {

    MessageCounter.reset()
    DepthHistogram.reset()

    /*
     * load graph
     */
    val edges =
      GraphLoader.loadEdges(graphPath)

    /*
     * build adjacency
     */
    val adj =
      edges
        .groupBy(_._1)
        .map { case (src, es) =>

          val labelMap =
            es.groupBy(_._3)
              .map { case (l, ls) =>
                l -> ls.map(_._2).toArray
              }

          src -> labelMap
        }

    /*
     * visited (关键)
     *
     * (v,q,depth)
     */
    val visited =
      mutable.Set[(Long,Int,Int)]()

    /*
     * vertices
     */
    val vertices =
      edges.flatMap(e => Seq(e._1,e._2)).toSet

    val startStates =
      nfa.epsilonClosure(Set(nfa.startState))

    /*
     * frontier
     */
    var frontier =
      mutable.ArrayBuffer[State]()

    /*
     * initialization
     */
    for(v <- vertices; s <- startStates){

      val st =
        State(v,s,0)

      frontier.append(st)

      visited.add((v,s,0))

      DepthHistogram.record(0)

    }

    /*
     * iteration
     */
    var iteration = 0

    while(frontier.nonEmpty){

      iteration += 1

      val nextFrontier =
        mutable.ArrayBuffer[State]()

      frontier.foreach { cur =>

        val v = cur.v
        val q = cur.q
        val d = cur.depth

        val neighbors =
          adj.getOrElse(v,Map())

        neighbors.foreach {

          case (label,targets) =>

            val transitions =
              nfa.transitions
                .getOrElse(q,Seq())
                .filter(_.label == label)

            for(t <- transitions){

              val closure =
                nfa.epsilonClosure(Set(t.next))

              for(dst <- targets){

                for(ns <- closure){

                  val newDepth = d + 1

                  if(StateControl.allow(newDepth)){

                    val key =
                      (dst,ns,newDepth)

                    if(!visited.contains(key)){

                      visited.add(key)

                      nextFrontier.append(
                        State(dst,ns,newDepth)
                      )

                      MessageCounter.increment()

                      DepthHistogram.record(newDepth)

                    }

                  }

                }

              }

            }

        }

      }

      frontier = nextFrontier

    }

    /*
     * statistics
     */
    val matchVertices =
      visited
        .filter{
          case (_,s,_) =>
            nfa.finalStates.contains(s)
        }
        .map(_._1)
        .toSet
        .size

    val maxDepth =
      visited.map(_._3).max

    println()
    println("===== Async RPQ Result =====")

    println("Vertices: " + vertices.size)
    println("Edges: " + edges.size)

    println("Match vertices: " + matchVertices)

    println("Messages: " + MessageCounter.get())

    println("Iterations: " + iteration)

    println("Max depth: " + maxDepth)

    DepthHistogram.print()

  }

}