package engine

import automaton.NFA
import model.AllPairsVertexState
import org.apache.spark.graphx._

/**
 * 标准 all-pairs RPQ 的朴素 GraphX 基线。
 *
 * 该实现不使用标签索引、剪枝或异步调度。每轮扫描图边，并传播上一轮新发现的
 * (source, NFA state)。同一个乘积状态只访问一次，因此带环图能够自然收敛。
 */
object NaiveStateEngine {

  private type ProductKey = (VertexId, Int)
  private type StateMessage = Map[ProductKey, Int]

  def run(
      graph: Graph[Int, String],
      nfa: NFA,
      maxIter: Int
  ): GraphXAllPairsResult = {
    require(maxIter >= 0, s"maxIter 不能为负数，收到：$maxIter")

    val initialNfaStates = nfa.epsilonClosure(Set(nfa.startState))

    var current = graph
      .mapVertices { case (vertexId, _) =>
        val initial = initialNfaStates.iterator
          .map(state => ((vertexId, state), 0))
          .toMap
        AllPairsVertexState(initial, initial)
      }
      // GraphX 可能已经给继承的 VertexRDD 指定缓存级别，沿用默认级别最稳妥。
      .cache()

    // 固定初始物化边界，避免首轮计时混入图状态初始化。
    current.vertices.count()

    var iteration = 0
    var converged = false
    var metrics = Vector.empty[GraphXIterationMetric]
    val executionStart = System.nanoTime()

    while (iteration < maxIter && !converged) {
      /*
       * 只发送目标顶点尚未访问过的乘积状态。多条边产生相同状态时，
       * mergeMsg 取最小深度，保证集合语义和最短见证深度。
       */
      val messages = current.aggregateMessages[StateMessage](
        ctx => {
          if (ctx.srcAttr.frontier.nonEmpty) {
            var outgoing = Map.empty[ProductKey, Int]

            ctx.srcAttr.frontier.foreach { case ((source, state), depth) =>
              nfa.transitions.getOrElse(state, Set.empty).foreach { transition =>
                if (transition.label == ctx.attr) {
                  val nextDepth = depth + 1
                  nfa.epsilonClosure(Set(transition.next)).foreach { nextState =>
                    val key = (source, nextState)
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
            }

            if (outgoing.nonEmpty) ctx.sendToDst(outgoing)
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
      engineName = "naive",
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
