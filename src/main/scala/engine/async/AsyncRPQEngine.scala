package engine.async

import automaton.NFA
import utils.GraphLoader
import utils.MessageCounter
import metrics.DepthHistogram
import metrics.IterationMetrics

import scala.collection.mutable

object AsyncRPQEngine {

  def run(
      graphPath: String,
      nfa: NFA,
      workers: Int = 4
  ): Unit = {

    AsyncConfig.NUM_WORKERS = workers
    AsyncConfig.NUM_PARTITIONS = workers

    MessageCounter.reset()
    DepthHistogram.reset()
    IterationMetrics.reset()

    /*
     * load edges
     */
    val edges =
      GraphLoader.loadEdges(graphPath)

    /*
     * adjacency list
     */
    val adjacency =
      edges
        .groupBy(_._1)
        .map { case (src, es) =>

          val list =
            es.map(e => (e._3, e._2)).toList

          src -> list
        }

    /*
     * partition manager
     */
    val partitionManager =
      new PartitionManager(workers)

    /*
     * partition graph
     */
    val partition =
      new GraphPartition(
        adjacency,
        workers
      )

    /*
     * worker queues
     */
    val queues =
      Array.fill(workers)(
        new WorkerQueue()
      )

    /*
     * router
     */
    val router =
      new MessageRouter(
        queues,
        partition
      )

    /*
     * workers
     */
    val workerObjs =
      (0 until workers).map { i =>

        val local =
          partition.localEdges
            .getOrElse(i, mutable.Map())
            .toMap

        new Worker(
          i,
          local,
          queues(i),
          router,
          partitionManager,
          nfa
        )

      }.toArray

    val coordinator =
      new Coordinator(workerObjs)

    /*
     * collect vertices
     */
    val vertices =
      edges.flatMap(e => Seq(e._1, e._2)).toSet

    /*
     * start states
     */
    val startStates =
      nfa.epsilonClosure(Set(nfa.startState))

    /*
     * initialize messages
     */
    vertices.foreach { v =>

      val worker =
        partitionManager.workerOf(v)

      startStates.foreach { s =>

        router.send(
          worker,
          AsyncMessage(v,s,0)
        )

      }

    }

    /*
     * run async system
     */
    coordinator.run()

    /*
     * collect states
     */
    val states =
      workerObjs.flatMap(_.states)

    /*
     * match vertices
     */
    val matchVertices =
      states
        .filter{
          case ((_,s),_) =>
            nfa.finalStates.contains(s)
        }
        .map(_._1._1)
        .toSet
        .size

    /*
     * All source statistics
     */
    val depths =
      states
        .map(_._2)
        .filter(_ > 0)

    val pathCount =
      depths.size

    val longestPath =
      if(depths.isEmpty) 0
      else depths.max

    val avgDepth =
      if(depths.isEmpty) 0.0
      else depths.sum.toDouble / depths.size

    println()
    println("========= Experiment Result =========")

    println("Vertices: " + vertices.size)
    println("Edges: " + edges.size)

    println("Match vertices: " + matchVertices)

    println("Iterations: " + IterationMetrics.size)

    println("Messages: " + MessageCounter.get())

    println("Max depth: " + longestPath)
    println("Avg depth: " + avgDepth)

    println()

    IterationMetrics.print()

    println()

    println("========= Distributed Metrics =========")

    println("Path count: " + pathCount)
    println("Longest path: " + longestPath)
    println("Average path length: " + avgDepth)

    println()

    DepthHistogram.print()

  }

}