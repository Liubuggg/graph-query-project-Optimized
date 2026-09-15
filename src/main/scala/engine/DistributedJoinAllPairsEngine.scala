package engine

import automaton.NFA
import model.AllPairsVertexState
import org.apache.spark.graphx._

/**
 * Delta/Frontier 共用的分布式 join 执行骨架。
 *
 * 图边始终保留为 RDD，不再 collect 到 Driver。两种引擎唯一的执行差别是：
 * Delta 先让全部顶点参与 join，再检查 delta；Frontier 先过滤活跃顶点再 join。
 */
private[engine] object DistributedJoinAllPairsEngine {

  private type ProductKey = (VertexId, Int)
  private type StateMessage = Map[ProductKey, Int]

  def run(
      graph: Graph[Int, String],
      nfa: NFA,
      maxIter: Int,
      engineName: String,
      filterActiveVerticesBeforeJoin: Boolean
  ): GraphXAllPairsResult = {
    require(maxIter >= 0, s"maxIter 不能为负数，收到：$maxIter")

    val sparkContext = graph.vertices.sparkContext

    // 预先把一次字符转移及其目标 ε-闭包编译好，迭代中不重复遍历 NFA。
    val compiledTransitions = nfa.transitions.toSeq
      .flatMap { case (sourceState, transitions) =>
        transitions
          .filterNot(_.label == "ε")
          .map { transition =>
            (sourceState, transition.label) ->
              nfa.epsilonClosure(Set(transition.next))
          }
      }
      .groupBy(_._1)
      .map { case (key, entries) => key -> entries.flatMap(_._2).toSet }

    val broadcastTransitions = sparkContext.broadcast(compiledTransitions)
    val initialNfaStates = nfa.epsilonClosure(Set(nfa.startState))

    // 邻接关系按源点分区存放，避免旧实现把全部边收集到单个 Driver。
    val edgesBySource = graph.edges
      .map(edge => (edge.srcId, (edge.attr, edge.dstId)))
      .cache()
    edgesBySource.count()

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
      val propagationVertices =
        if (filterActiveVerticesBeforeJoin) {
          current.vertices.filter { case (_, state) => state.frontier.nonEmpty }
        } else {
          current.vertices
        }

      val candidates = propagationVertices
        .join(edgesBySource)
        .flatMap { case (_, (vertexState, (edgeLabel, destination))) =>
          if (vertexState.frontier.isEmpty) {
            Iterator.empty
          } else {
            val transitions = broadcastTransitions.value
            // 同一条边上也可能由不同 NFA 分支生成同一乘积状态；显式取最小
            // 深度，不依赖 Map.toMap 对重复 key 的覆盖顺序。
            val outgoing = vertexState.frontier.iterator.flatMap {
              case ((source, state), depth) =>
                transitions
                  .getOrElse((state, edgeLabel), Set.empty)
                  .iterator
                  .map(nextState => ((source, nextState), depth + 1))
            }.foldLeft(Map.empty[ProductKey, Int]) {
              case (merged, (key, depth)) =>
                val bestDepth = merged.get(key).map(math.min(_, depth)).getOrElse(depth)
                merged.updated(key, bestDepth)
            }

            if (outgoing.isEmpty) Iterator.empty
            else Iterator.single(destination -> outgoing)
          }
        }
        .reduceByKey(mergeMinimumDepth)

      val nextVertices = current.vertices
        .leftOuterJoin(candidates)
        .mapValues { case (oldState, maybeCandidates) =>
          val additions = maybeCandidates
            .getOrElse(Map.empty[ProductKey, Int])
            .filterNot { case (key, _) => oldState.states.contains(key) }

          AllPairsVertexState(
            states = oldState.states ++ additions,
            frontier = additions
          )
        }
        .cache()

      // 一次 action 同时物化本轮结果并取得统一统计。
      val roundStats = nextVertices
        .map { case (_, state) =>
          val depths = state.frontier.values
          val maxDepth = if (depths.isEmpty) 0 else depths.max
          (state.frontier.size.toLong, if (state.frontier.nonEmpty) 1L else 0L, maxDepth)
        }
        .fold((0L, 0L, 0)) { case ((statesA, verticesA, depthA), (statesB, verticesB, depthB)) =>
          (statesA + statesB, verticesA + verticesB, math.max(depthA, depthB))
        }

      val previous = current
      current = Graph(nextVertices, graph.edges)
      previous.vertices.unpersist(blocking = false)

      val (newProductStates, activeVertices, maxDepth) = roundStats
      if (newProductStates == 0) {
        metrics :+= GraphXIterationMetric(iteration + 1, 0L, 0L, 0)
        converged = true
      } else {
        metrics :+= GraphXIterationMetric(
          iteration = iteration + 1,
          newProductStates = newProductStates,
          activeVertices = activeVertices,
          maxDepth = maxDepth
        )
        iteration += 1
      }
    }

    edgesBySource.unpersist(blocking = false)
    val executionTimeMs = (System.nanoTime() - executionStart) / 1000000L
    GraphXAllPairsResult(
      engineName = engineName,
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
