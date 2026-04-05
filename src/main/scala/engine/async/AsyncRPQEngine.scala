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
  val BATCH_SIZE  = 256

  def run(
      graphPath: String,
      nfa: NFA
  ): Unit = {

    MessageCounter.reset()
    DepthHistogram.reset()

    /*
     * ===============================
     * load edges
     * ===============================
     */

    val edges =
      GraphLoader.loadEdges(graphPath)

    /*
     * ===============================
     * build adjacency
     * ===============================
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
     * ===============================
     * worker queues
     * ===============================
     */

    val workQueues =
      Array.fill(NUM_WORKERS)(
        new mutable.Queue[State]()
      )

    val outgoingBuffers =
      Array.fill(NUM_WORKERS)(
        mutable.ArrayBuffer[(Int,State)]()
      )

    val incomingBuffers =
      Array.fill(NUM_WORKERS)(
        mutable.ArrayBuffer[State]()
      )

    /*
     * ===============================
     * visited states
     * ===============================
     */

    val visited =
      mutable.Set[(Long,Int,Int)]()

    /*
     * ===============================
     * vertices
     * ===============================
     */

    val vertices =
      edges.flatMap(e => Seq(e._1,e._2)).toSet

    val startStates =
      nfa.epsilonClosure(Set(nfa.startState))

    /*
     * ===============================
     * initialization
     * ===============================
     */

    for(v <- vertices; s <- startStates){

      val wid = (v % NUM_WORKERS).toInt

      val st =
        State(v,s,0)

      workQueues(wid).enqueue(st)

      visited.add((v,s,0))

    }

    /*
     * ===============================
     * async loop
     * ===============================
     */

    var active = true

    while(active){

      active = false

      /*
       * workers process local queue
       */

      for(wid <- 0 until NUM_WORKERS){

        val queue =
          workQueues(wid)

        var processed = 0

        while(queue.nonEmpty && processed < BATCH_SIZE){

          processed += 1

          val cur =
            queue.dequeue()

          val v = cur.v
          val q = cur.q
          val d = cur.depth

          val neighbors =
            adj.getOrElse(v,Map())

          neighbors.foreach {

            case (label,targets) =>

              val nextStates =
                nfa.transitions
                  .getOrElse(q,Seq())
                  .filter(_.label == label)
                  .map(_.next)

              if(nextStates.nonEmpty){

                for(dst <- targets){

                  for(ns <- nextStates){

                    val closure =
                      nfa.epsilonClosure(Set(ns))

                    closure.foreach { cs =>

                      val newDepth = d + 1

                      if(StateControl.allow(newDepth)){

                        val key =
                          (dst,cs,newDepth)

                        if(!visited.contains(key)){

                          visited.add(key)

                          val targetWorker =
                            (dst % NUM_WORKERS).toInt

                          val msg =
                            State(dst,cs,newDepth)

                          outgoingBuffers(wid)
                            .append((targetWorker,msg))

                          MessageCounter.increment()

                          DepthHistogram.record(newDepth)

                        }

                      }

                    }

                  }

                }

              }

          }

        }

      }

      /*
       * simulate network routing
       */

      for(wid <- 0 until NUM_WORKERS){

        outgoingBuffers(wid).foreach {

          case (target,msg) =>

            incomingBuffers(target)
              .append(msg)

        }

        outgoingBuffers(wid).clear()

      }

      /*
       * deliver messages
       */

      for(wid <- 0 until NUM_WORKERS){

        val buffer =
          incomingBuffers(wid)

        if(buffer.nonEmpty)
          active = true

        buffer.foreach { s =>
          workQueues(wid).enqueue(s)
        }

        buffer.clear()

      }

    }

    /*
     * ===============================
     * statistics
     * ===============================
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

    println("Max depth: " + maxDepth)

    DepthHistogram.print()

  }

}