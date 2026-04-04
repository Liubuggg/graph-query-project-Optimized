package engine

import automaton.NFA
import utils.GraphLoader
import utils.MessageCounter
import metrics.DepthHistogram

import scala.collection.mutable

object AsyncRPQEngine {

  case class State(v: Long, q: Int, depth: Int)

  def run(
      graphPath: String,
      nfa: NFA,
      maxDepthLimit: Int = Int.MaxValue
  ): Unit = {

    MessageCounter.reset()
    DepthHistogram.reset()

    val edges = GraphLoader.loadEdges(graphPath)

    val numWorkers = 4

    val adj =
      edges.groupBy(_._1)

    val workerQueues =
      Array.fill(numWorkers)(mutable.Queue[State]())

    val visited =
      mutable.Map[(Long, Int), Int]()

    val vertices =
      edges.flatMap(e => Seq(e._1, e._2)).toSet

    val startStates =
      nfa.epsilonClosure(Set(nfa.startState))

    // =========================
    // metrics
    // =========================
    var localMsg = 0
    var remoteMsg = 0

    val workerLoad =
      Array.fill(numWorkers)(0)

    val maxQueueSize =
      Array.fill(numWorkers)(0)

    // =========================
    // all-source initialization
    // =========================
    for (v <- vertices; s <- startStates) {

      val wid =
        (v % numWorkers).toInt

      workerQueues(wid)
        .enqueue(State(v, s, 0))

      visited((v, s)) = 0
    }

    var maxDepth = 0

    // =========================
    // async execution
    // =========================
    var active = true

    while (active) {

      active = false

      for (wid <- 0 until numWorkers) {

        val queue = workerQueues(wid)

        if (queue.size > maxQueueSize(wid))
          maxQueueSize(wid) = queue.size

        if (queue.nonEmpty) {

          active = true

          val current =
            queue.dequeue()

          workerLoad(wid) += 1

          val v = current.v
          val q = current.q
          val depth = current.depth

          maxDepth =
            Math.max(maxDepth, depth)

          if (depth < maxDepthLimit) {

            val neighbors =
              adj.getOrElse(v, Seq())

            neighbors.foreach {

              case (_, dst, label) =>

                val transitions =
                  nfa.transitions.getOrElse(q, Seq())

                transitions.foreach { t =>

                  if (t.label == label) {

                    val closure =
                      nfa.epsilonClosure(Set(t.next))

                    closure.foreach { ns =>

                      val newDepth =
                        depth + 1

                      val key =
                        (dst, ns)

                      val prev =
                        visited.getOrElse(key, Int.MinValue)

                      // ⭐ allow deeper paths
                      if (newDepth > prev) {

                        visited(key) =
                          newDepth

                        val target =
                          (dst % numWorkers).toInt

                        if (target == wid)
                          localMsg += 1
                        else
                          remoteMsg += 1

                        workerQueues(target)
                          .enqueue(State(dst, ns, newDepth))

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

    // =========================
    // statistics
    // =========================

    val verticesCount =
      vertices.size

    val edgesCount =
      edges.size

    val matchVertices =
      visited
        .filter {
          case ((_, s), _) =>
            nfa.finalStates.contains(s)
        }
        .map(_._1._1)
        .toSet
        .size

    val depths =
      visited.values

    val avgDepth =
      if (depths.isEmpty) 0
      else depths.sum.toDouble / depths.size

    // =========================
    // output
    // =========================

    println()
    println("========= Async Experiment Result =========")

    println(s"Vertices: $verticesCount")
    println(s"Edges: $edgesCount")
    println(s"Match vertices: $matchVertices")

    println(s"Messages: ${MessageCounter.get()}")

    println(s"Max depth: $maxDepth")
    println(s"Avg depth: $avgDepth")

    println()
    println("---- Communication ----")
    println(s"Local Messages: $localMsg")
    println(s"Remote Messages: $remoteMsg")

    println()
    println("---- Worker Load ----")

    workerLoad.zipWithIndex.foreach {
      case (load, i) =>
        println(s"Worker $i load: $load")
    }

    val maxLoad =
      workerLoad.max

    val minLoad =
      workerLoad.min

    val imbalance =
      if (maxLoad == 0) 0
      else maxLoad.toDouble / Math.max(1, minLoad)

    println(s"Load imbalance: $imbalance")

    println()
    println("---- Queue Stats ----")

    maxQueueSize.zipWithIndex.foreach {
      case (s, i) =>
        println(s"Worker $i max queue: $s")
    }

    println()

    DepthHistogram.print()

  }

}