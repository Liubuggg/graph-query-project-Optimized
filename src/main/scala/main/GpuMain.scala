package main

import automaton.NFAConstructor
import gpu.{GpuEngineConfig, GpuGraphLoader, GpuRPQEngine}
import org.apache.spark.sql.SparkSession
import org.apache.spark.sql.functions._
import org.apache.spark.storage.StorageLevel
import query.{QueryMapper, QueryParser}

/**
 * 本科毕设 GPU 迁移基础版入口。
 *
 * 参数：dataset mode engine query maxIterations backend
 * 示例：data.txt labeled optimized Q1 7 gpu
 *
 * backend=cpu：用 CPU 执行同一套 DataFrame 算法，作为 GPU 的直接对照。
 * backend=gpu：要求 spark-submit 已加载 NVIDIA Spark SQL GPU 插件。
 */
object GpuMain {

  def main(args: Array[String]): Unit = {
    if (args.length < 6) {
      println("Usage: dataset mode engine query maxIterations backend(cpu|gpu)")
      sys.exit(1)
    }

    val dataset = args(0)
    val mode = args(1)
    val engineName = args(2)
    val queryName = args(3)
    val maxIterations = args(4).toInt
    val backend = args(5).toLowerCase

    if (backend != "cpu" && backend != "gpu") {
      throw new IllegalArgumentException(s"backend 必须是 cpu 或 gpu，收到：$backend")
    }

    // 不在代码中设置 master、CPU 核数和内存，统一交给 spark-submit/Slurm。
    val spark = SparkSession.builder()
      .appName(s"DFI-RPQ-$backend")
      .config("spark.serializer", "org.apache.spark.serializer.KryoSerializer")
      .getOrCreate()

    // 集群日志保留 WARN 及以上；迭代指标由本程序单独、稳定地打印。
    spark.sparkContext.setLogLevel("WARN")

    val sparkConf = spark.sparkContext.getConf
    val pluginNames = sparkConf.get("spark.plugins", "")
    val rapidsEnabled =
      pluginNames.contains("com.nvidia.spark.SQLPlugin") &&
        sparkConf.getBoolean("spark.rapids.sql.enabled", false)

    if (backend == "gpu" && !rapidsEnabled) {
      spark.stop()
      throw new IllegalStateException(
        "backend=gpu，但没有检测到 NVIDIA Spark SQL GPU 插件。" +
          "请使用 scripts/slurm/run_gpu_basic.sbatch 提交。"
      )
    }

    val config = GpuEngineConfig.fromName(engineName)
    val totalStart = System.nanoTime()

    println("================================")
    println(s"Dataset       : $dataset")
    println(s"Mode          : $mode")
    println(s"Engine        : ${config.engineName}")
    println(s"Query         : $queryName")
    println(s"Max iterations: $maxIterations")
    println(s"Backend       : $backend")
    println(s"RAPIDS enabled: $rapidsEnabled")
    println("================================")

    val edges = GpuGraphLoader.loadEdges(spark, dataset, mode)
    val vertices = GpuGraphLoader.buildVertices(edges)

    val edgeCount = edges.count()
    val vertexCount = vertices.count()

    require(vertexCount > 0, s"数据集 $dataset 没有可查询的顶点")

    val rpq = QueryMapper.map(dataset, queryName)
    val nfa = NFAConstructor.build(QueryParser.parse(rpq))

    println(s"RPQ           : $rpq")
    println()
    println("===== Iteration Metrics =====")
    println("iter messages activeVertices maxDepth")

    val runResult = GpuRPQEngine.run(
      spark,
      edges,
      vertices,
      nfa,
      maxIterations,
      config
    )

    runResult.iterations.foreach { metric =>
      println(
        s"${metric.iteration} ${metric.messages} " +
          s"${metric.activeVertices} ${metric.maxDepth}"
      )
    }

    val states = runResult.states
    val finalStates = nfa.finalStates.toSeq

    val resultPairs = states
      .filter(col("state").isin(finalStates: _*))
      .groupBy(col("source"), col("v").as("target"))
      // 同一答案对可能通过多个接受状态到达；保留最短见证路径长度。
      .agg(min("depth").as("shortestDepth"))
      .persist(StorageLevel.MEMORY_AND_DISK)

    val resultPairCount = resultPairs.count()
    val matchVertices = resultPairs.select("target").distinct().count()
    val matchSources = resultPairs.select("source").distinct().count()

    val stateCount = states.count()
    val reachedProductPairs = states.select("source", "v").distinct().count()
    val pairDepthSummary = resultPairs
      .agg(
        max("shortestDepth").as("maxDepth"),
        avg("shortestDepth").as("avgDepth")
      )
      .first()

    val maxDepth = Option(pairDepthSummary.getAs[Integer]("maxDepth"))
      .map(_.intValue())
      .getOrElse(0)
    val avgDepth = Option(pairDepthSummary.getAs[java.lang.Double]("avgDepth"))
      .map(_.doubleValue())
      .getOrElse(0.0)

    val statesPerProductPair = states
      .groupBy("source", "v")
      .count()

    val stateWidthSummary = statesPerProductPair
      .agg(
        avg("count").as("avgStates"),
        max("count").as("maxStates")
      )
      .first()

    val avgStatesPerProductPair =
      stateWidthSummary.getAs[java.lang.Double]("avgStates").doubleValue()
    val maxStatesPerProductPair = stateWidthSummary.getAs[Long]("maxStates")

    val totalMessages = runResult.iterations.map(_.messages).sum
    val totalTimeMs = (System.nanoTime() - totalStart) / 1000000L
    val totalSeconds = math.max(totalTimeMs / 1000.0, 0.001)
    val jvm = Runtime.getRuntime
    val jvmMemoryMb = (jvm.totalMemory() - jvm.freeMemory()) / 1024L / 1024L

    println()
    println("========= Experiment Result =========")
    println(s"Vertices: $vertexCount")
    println(s"Edges: $edgeCount")
    println(s"Result pairs: $resultPairCount")
    println(s"Match source vertices: $matchSources")
    println(s"Match vertices: $matchVertices")
    println(s"Iterations: ${runResult.iterations.count(_.messages > 0)}")
    println(s"Messages: $totalMessages")
    println(s"Converged: ${runResult.converged}")
    println(s"Execution Time(ms): $totalTimeMs")
    println(s"Core Iteration Time(ms): ${runResult.executionTimeMs}")
    println(s"Max shortest result depth: $maxDepth")
    println(s"Avg shortest result depth: $avgDepth")
    println()
    println("===== State Statistics =====")
    println(s"Total product states: $stateCount")
    println(s"Reached source-vertex pairs: $reachedProductPairs")
    println(s"Avg states per reached pair: $avgStatesPerProductPair")
    println(s"Max states per reached pair: $maxStatesPerProductPair")
    println()
    println(
      s"All-pairs result selectivity: " +
        s"${resultPairCount.toDouble / (vertexCount.toDouble * vertexCount.toDouble)}"
    )
    println(s"Match target vertex ratio: ${matchVertices.toDouble / vertexCount}")
    println(s"Throughput(edges/s): ${edgeCount.toDouble / totalSeconds}")
    println(s"Memory Usage(MB): $jvmMemoryMb")
    println(s"Execution Backend: $backend")
    println(s"RAPIDS Enabled: $rapidsEnabled")
    println("GPU memory is recorded by the Slurm monitoring script.")

    if (!runResult.converged) {
      println(
        s"WARNING: 达到 maxIterations=$maxIterations 时仍有新状态，" +
          "结果可能是不完整的 all-pairs RPQ 前缀。"
      )
    }

    resultPairs.unpersist()
    states.unpersist()
    vertices.unpersist()
    edges.unpersist()
    spark.stop()
  }
}
