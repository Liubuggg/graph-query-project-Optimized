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

    val startTime = System.currentTimeMillis()

    val edges = GraphLoader.loadEdges(graphPath)

    val numWorkers = 4

    val adj = edges.groupBy(_._1)

    val workerQueues =
      Array.fill(numWorkers)(mutable.Queue[State]())

    val visited =
      mutable.Map[(Long, Int), Int]()

    val vertices =
      edges.flatMap(e => Seq(e._1, e._2)).toSet

    val startStates =
      nfa.epsilonClosure(Set(nfa.startState))

    // =========================
    // ⭐ metrics（论文增强）
    // =========================
    var localMsg = 0
    var remoteMsg = 0

    val workerLoad =
      Array.fill(numWorkers)(0)   // 总处理任务数

    val maxQueueSize =
      Array.fill(numWorkers)(0)

    // =========================
    // init (all-source)
    // =========================
    for (v <- vertices; s <- startStates) {

      val wid = (v % numWorkers).toInt

      workerQueues(wid).enqueue(State(v, s, 0))
      visited((v, s)) = 0
    }

    var maxDepth = 0

    var active = true

    // =========================
    // Async execution
    // =========================
    while (active) {

      active = false

      for (wid <- 0 until numWorkers) {

        val queue = workerQueues(wid)

        // ⭐ 记录队列峰值
        if (queue.size > maxQueueSize(wid))
          maxQueueSize(wid) = queue.size

        if (queue.nonEmpty) {

          active = true

          val current = queue.dequeue()

          workerLoad(wid) += 1

          val v = current.v
          val q = current.q
          val depth = current.depth

          maxDepth = Math.max(maxDepth, depth)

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

                      val newDepth = depth + 1
                      val key = (dst, ns)

                      val prev =
                        visited.getOrElse(key, Int.MinValue)

                      if (newDepth > prev) {

                        visited(key) = newDepth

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

    val endTime = System.currentTimeMillis()

    // =========================
    // 输出
    // =========================
    println("========== Async RPQ (FULL PAPER++) ==========")

    println(s"States: ${visited.size}")
    println(s"Max Depth: $maxDepth")
    println(s"Messages: ${MessageCounter.get()}")

    println()
    println("---- Communication ----")
    println(s"Local Messages: $localMsg")
    println(s"Remote Messages: $remoteMsg")

    val commCost = remoteMsg.toDouble
    println(s"Estimated Network Cost: $commCost")

    println()
    println("---- Worker Load ----")
    workerLoad.zipWithIndex.foreach {
      case (load, i) =>
        println(s"Worker $i load: $load")
    }

    val maxLoad = workerLoad.max
    val minLoad = workerLoad.min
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
    println(s"Time: ${endTime - startTime} ms")
  }
}