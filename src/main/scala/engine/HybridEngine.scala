package engine

import automaton.NFA
import model.AllPairsVertexState
import optimization.{EpsilonCache, TransitionMatrix}
import org.apache.spark.graphx._

/**
 * 标准 all-pairs RPQ 的 Hybrid 版本。
 *
 * 组合 LabelIndex 的转移矩阵与 frontier 增量传播。ε-闭包在 Driver 预计算后
 * 随任务闭包发送；与 optimized 的区别是 optimized 还会显式广播 ε-闭包。
 */
object HybridEngine {

  private type ProductKey = (VertexId, Int)
  private type StateMessage = Map[ProductKey, Int]

  def run(
      graph: Graph[Int, String],
      nfa: NFA,
      maxIter: Int
  ): GraphXAllPairsResult = {
    require(maxIter >= 0, s"maxIter 不能为负数，收到：$maxIter")

    val sparkContext = graph.vertices.sparkContext
    val transitionMatrix = sparkContext.broadcast(TransitionMatrix.build(nfa))
    val epsilonClosures = EpsilonCache.build(nfa)
    val initialNfaStates = epsilonClosures
      .getOrElse(nfa.startState, Set(nfa.startState))

    var current = graph
      .mapVertices { case (vertexId, _) =>
        val initial = initialNfaStates.iterator
          .map(state => ((vertexId, state), 0))
          .toMap
        AllPairsVertexState(initial, initial)
      }
      .cache()
    current.vertices.count()

    var iteration = 0
    var converged = false
    var metrics = Vector.empty[GraphXIterationMetric]
    val executionStart = System.nanoTime()

    while (iteration < maxIter && !converged) {
      val messages = current.aggregateMessages[StateMessage](
        ctx => {
          if (ctx.srcAttr.frontier.nonEmpty) {
            val matrix = transitionMatrix.value
            matrix.labelMap.get(ctx.attr).foreach { labelId =>
              var outgoing = Map.empty[ProductKey, Int]

              ctx.srcAttr.frontier.foreach { case ((source, state), depth) =>
                matrix.table(state)(labelId).foreach { rawNextState =>
                  val nextDepth = depth + 1
                  epsilonClosures.getOrElse(rawNextState, Set(rawNextState)).foreach {
                    nextState =>
                      val key = (source, nextState)
                      if (!ctx.dstAttr.states.contains(key)) {
                        val bestDepth = outgoing.get(key)
                          .map(math.min(_, nextDepth))
                          .getOrElse(nextDepth)
                        outgoing = outgoing.updated(key, bestDepth)
                      }
                  }
                }
              }

              if (outgoing.nonEmpty) ctx.sendToDst(outgoing)
            }
          }
        },
        (left, right) => mergeMinimumDepth(left, right),
        TripletFields.All
      ).cache()

      val activeVertices = messages.count()
      if (activeVertices == 0) {
        metrics :+= GraphXIterationMetric(iteration + 1, 0L, 0L, 0)
        messages.unpersist(blocking = false)
        converged = true
      } else {
        val newProductStates = messages
          .map { case (_, states) => states.size.toLong }
          .fold(0L)(_ + _)
        val maxDepth = messages.flatMap { case (_, states) => states.values }.max()

        metrics :+= GraphXIterationMetric(
          iteration + 1,
          newProductStates,
          activeVertices,
          maxDepth
        )

        val previous = current
        val next = current
          .outerJoinVertices(messages) { case (_, oldState, maybeMessage) =>
            val additions = maybeMessage
              .getOrElse(Map.empty[ProductKey, Int])
              .filterNot { case (key, _) => oldState.states.contains(key) }
            AllPairsVertexState(oldState.states ++ additions, additions)
          }
          .cache()

        next.vertices.count()
        current = next
        previous.vertices.unpersist(blocking = false)
        messages.unpersist(blocking = false)
        iteration += 1
      }
    }

    val executionTimeMs = (System.nanoTime() - executionStart) / 1000000L
    GraphXAllPairsResult(
      engineName = "hybrid",
      graph = current,
      iterations = metrics,
      converged = converged,
      executionTimeMs = executionTimeMs
    )
  }

  private def mergeMinimumDepth(
      left: StateMessage,
      right: StateMessage
  ): StateMessage = {
    right.foldLeft(left) { case (merged, (key, depth)) =>
      val bestDepth = merged.get(key).map(math.min(_, depth)).getOrElse(depth)
      merged.updated(key, bestDepth)
    }
  }
}
