package utils

import automaton.NFA
import engine.GraphXAllPairsResult
import org.apache.spark.graphx.Graph
import org.apache.spark.storage.StorageLevel

/** 为已经迁移到标准 all-pairs 语义的 GraphX 引擎输出统一统计。 */
object AllPairsExperimentLogger {

  def log(
      dataset: String,
      query: String,
      inputGraph: Graph[Int, String],
      result: GraphXAllPairsResult,
      nfa: NFA,
      totalStartTimeMs: Long
  ): Unit = {
    val graph = result.graph
    val vertexCount = inputGraph.vertices.count()
    val edgeCount = inputGraph.edges.count()
    require(vertexCount > 0, s"数据集 $dataset 没有可查询的顶点")

    val answers = graph.vertices
      .flatMap { case (target, vertexState) =>
        vertexState.states.iterator.collect {
          case ((source, state), depth) if nfa.finalStates.contains(state) =>
            ((source, target), depth)
        }
      }
      .reduceByKey((left, right) => math.min(left, right))
      .persist(StorageLevel.MEMORY_AND_DISK)

    val resultPairCount = answers.count()
    val matchSources = answers.keys.map(_._1).distinct().count()
    val matchTargets = answers.keys.map(_._2).distinct().count()
    val answerDepths = answers.values.persist(StorageLevel.MEMORY_AND_DISK)
    val hasAnswers = resultPairCount > 0
    val maxDepth = if (hasAnswers) answerDepths.max() else 0
    val avgDepth = if (hasAnswers) answerDepths.sum() / resultPairCount else 0.0

    val totalProductStates = graph.vertices
      .map { case (_, state) => state.states.size.toLong }
      .fold(0L)(_ + _)
    val reachedSourceVertexPairs = graph.vertices
      .map { case (_, state) => state.states.keysIterator.map(_._1).toSet.size.toLong }
      .fold(0L)(_ + _)
    val maxStatesPerReachedPair = graph.vertices
      .flatMap { case (_, state) =>
        state.states.keysIterator
          .toSeq
          .groupBy(_._1)
          .valuesIterator
          .map(_.size)
      }
      .fold(0)((left, right) => math.max(left, right))
    val avgStatesPerReachedPair =
      if (reachedSourceVertexPairs == 0) 0.0
      else totalProductStates.toDouble / reachedSourceVertexPairs

    val totalTimeMs = System.currentTimeMillis() - totalStartTimeMs
    val seconds = math.max(totalTimeMs / 1000.0, 0.001)
    val totalNewStates = result.iterations.map(_.newProductStates).sum
    val jvm = Runtime.getRuntime
    val memoryMb = (jvm.totalMemory - jvm.freeMemory) / 1024L / 1024L

    println()
    println("===== Iteration Metrics =====")
    println("iter newProductStates activeVertices maxDepth")
    result.iterations.foreach { metric =>
      println(
        s"${metric.iteration} ${metric.newProductStates} " +
          s"${metric.activeVertices} ${metric.maxDepth}"
      )
    }

    println()
    println("========= Standard All-Pairs RPQ Result =========")
    println(s"Dataset: $dataset")
    println(s"Query: $query")
    println(s"Vertices: $vertexCount")
    println(s"Edges: $edgeCount")
    println(s"Result pairs: $resultPairCount")
    println(s"Match source vertices: $matchSources")
    println(s"Match vertices: $matchTargets")
    println(s"Iterations: ${result.iterations.count(_.newProductStates > 0)}")
    println(s"New product states: $totalNewStates")
    println(s"Converged: ${result.converged}")
    println(s"Execution Time(ms): $totalTimeMs")
    println(s"Core Iteration Time(ms): ${result.executionTimeMs}")
    println(s"Max shortest result depth: $maxDepth")
    println(s"Avg shortest result depth: $avgDepth")

    println()
    println("===== State Statistics =====")
    println(s"Total product states: $totalProductStates")
    println(s"Reached source-vertex pairs: $reachedSourceVertexPairs")
    println(s"Avg states per reached pair: $avgStatesPerReachedPair")
    println(s"Max states per reached pair: $maxStatesPerReachedPair")

    val selectivity =
      resultPairCount.toDouble / (vertexCount.toDouble * vertexCount.toDouble)
    println()
    println(s"All-pairs result selectivity: $selectivity")
    println(s"Throughput(edges/s): ${edgeCount.toDouble / seconds}")
    println(s"Memory Usage(MB): $memoryMb")
    println(s"Execution Backend: GraphX CPU ${result.engineName}")

    if (!result.converged) {
      println("WARNING: 达到 maxIterations 时仍有新状态，结果可能不完整。")
    }

    answerDepths.unpersist(blocking = false)
    answers.unpersist(blocking = false)
  }
}
