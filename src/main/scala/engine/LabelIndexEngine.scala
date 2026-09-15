package engine

import automaton.NFA
import model.AllPairsVertexState
import optimization.TransitionMatrix
import org.apache.spark.graphx._

/**
 * 标准 all-pairs RPQ 的 LabelIndex 版本。
 *
 * 唯一专属优化是用二维矩阵按 (NFA 状态, 边标签) 查询转移。为保持该实验
 * 变量的原始含义，本版本每轮检查全部历史状态；目标端访问检查保证仍会收敛。
 */
object LabelIndexEngine {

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
    val initialNfaStates = nfa.epsilonClosure(Set(nfa.startState))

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
          val matrix = transitionMatrix.value
          matrix.labelMap.get(ctx.attr).foreach { labelId =>
            var outgoing = Map.empty[ProductKey, Int]

            // LabelIndex 对全部历史状态查矩阵；已访问目标状态不会再次发送。
            ctx.srcAttr.states.foreach { case ((source, state), depth) =>
              matrix.table(state)(labelId).foreach { rawNextState =>
                val nextDepth = depth + 1
                nfa.epsilonClosure(Set(rawNextState)).foreach { nextState =>
                  val key = (source, nextState)
                  if (!ctx.dstAttr.states.contains(key)) {
                    val bestDepth = outgoing.get(key).map(math.min(_, nextDepth)).getOrElse(nextDepth)
                    outgoing = outgoing.updated(key, bestDepth)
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
      engineName = "labelindex",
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
