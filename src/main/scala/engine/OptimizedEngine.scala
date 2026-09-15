package engine

import automaton.NFA
import model.AllPairsVertexState
import optimization.{EpsilonCache, TransitionMatrix}
import org.apache.spark.graphx._

/**
 * 标准 all-pairs RPQ 的 GraphX 优化实现。
 *
 * 与 naive 使用完全相同的乘积状态、去重和终止语义；差别仅在于本实现把
 * NFA 转移构造成矩阵，并缓存、广播每个状态的 ε-闭包，减少迭代中的查找开销。
 */
object OptimizedEngine {

  private type ProductKey = (VertexId, Int)
  private type StateMessage = Map[ProductKey, Int]

  def run(
      graph: Graph[Int, String],
      nfa: NFA,
      maxIter: Int
  ): GraphXAllPairsResult = {
    require(maxIter >= 0, s"maxIter 不能为负数，收到：$maxIter")

    val sparkContext = graph.vertices.sparkContext

    // 只缓存查询自动机数据，不改变任何 RPQ 状态或答案。
    val transitionMatrix = sparkContext.broadcast(TransitionMatrix.build(nfa))
    val epsilonClosures = sparkContext.broadcast(EpsilonCache.build(nfa))
    val initialNfaStates = epsilonClosures.value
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
                // NFAConstructor 生成的状态编号连续，矩阵下标与状态编号一致。
                matrix.table(state)(labelId).foreach { rawNextState =>
                  val nextDepth = depth + 1
                  val closure = epsilonClosures.value
                    .getOrElse(rawNextState, Set(rawNextState))

                  closure.foreach { nextState =>
                    val key = (source, nextState)
                    // 目标端剪枝只删除已经访问过的相同乘积状态，因此不丢答案。
                    if (!ctx.dstAttr.states.contains(key)) {
                      val bestDepth = outgoing.get(key) match {
                        case Some(previous) => math.min(previous, nextDepth)
                        case None           => nextDepth
                      }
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
        val iterationMaxDepth = messages
          .flatMap { case (_, states) => states.values }
          .max()

        metrics :+= GraphXIterationMetric(
          iteration = iteration + 1,
          newProductStates = newProductStates,
          activeVertices = activeVertices,
          maxDepth = iterationMaxDepth
        )

        val previous = current
        val next = current
          .outerJoinVertices(messages) { case (_, oldState, maybeMessage) =>
            val additions = maybeMessage
              .getOrElse(Map.empty[ProductKey, Int])
              .filterNot { case (key, _) => oldState.states.contains(key) }

            AllPairsVertexState(
              states = oldState.states ++ additions,
              frontier = additions
            )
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
      engineName = "optimized",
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
      val bestDepth = merged.get(key) match {
        case Some(previous) => math.min(previous, depth)
        case None           => depth
      }
      merged.updated(key, bestDepth)
    }
  }
}
