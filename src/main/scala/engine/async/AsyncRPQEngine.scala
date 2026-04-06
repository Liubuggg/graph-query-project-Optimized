package engine.async

import automaton.NFA
import utils.GraphLoader
import utils.MessageCounter
import metrics.DepthHistogram
import metrics.IterationMetrics
import metrics.DistributedMetrics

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
    DistributedMetrics.reset()

    val edges =
      GraphLoader.loadEdges(graphPath)

    val adjacency =
      edges
        .groupBy(_._1)
        .map { case (src, es) =>
          val list =
            es.map(e => (e._3, e._2)).toList
          src -> list
        }

    val partitionManager =
      new PartitionManager(workers)

    val partition =
      new GraphPartition(
        adjacency,
        workers
      )

    val queues =
      Array.fill(workers)(
        new WorkerQueue()
      )

    val router =
      new MessageRouter(
        queues,
        partition
      )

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

    val vertices =
      edges.flatMap(e => Seq(e._1, e._2)).toSet

    val startStates =
      nfa.epsilonClosure(Set(nfa.startState))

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

    coordinator.run()

    val states =
      workerObjs.flatMap(_.states)

    val matchVertices =
      states
        .filter{
          case ((_,s),_) =>
            nfa.finalStates.contains(s)
        }
        .map(_._1._1)
        .toSet
        .size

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

    println("========= Path Statistics =========")

    println("Path count: " + pathCount)
    println("Longest path: " + longestPath)
    println("Average path length: " + avgDepth)

    println()

    DepthHistogram.print()

    println()

    DistributedMetrics.print()

  }

}