package main

import org.apache.spark.sql.SparkSession
import utils.GraphLoader
import automaton.NFAConstructor
import utils.ExperimentLogger
import query.QueryMapper
import engine.NaiveStateEngine
import engine.DeltaEngine
import engine.OptimizedEngine
import engine.FrontierEngine
import engine.HybridEngine
import query.QueryParser
import query.ASTPrinter
import automaton.NFAPrinter
import metrics.IterationMetrics
import metrics.DistributedStatistics
import metrics.FrontierStatistics
import config.Config
import metrics.DepthHistogram
import engine.LabelIndexEngine
import engine.async.AsyncRPQEngine

object Main {

  def main(args: Array[String]): Unit = {

    if (args.length < 4) {
      println("Usage: dataset mode engine query")
      sys.exit(1)
    }

    val dataset = args(0)
    val mode    = args(1)
    val engine  = args(2)
    val query   = args(3)

    val spark =
      SparkSession.builder()
        .appName("RPQ Engine")
        .master("local[4]")

        // 提高内存
        .config("spark.driver.memory","3g")
        .config("spark.executor.memory","3g")

        // 计算配置
        .config("spark.default.parallelism","4")
        .config("spark.sql.shuffle.partitions","4")

        // Spark 内存分配
        .config("spark.storage.memoryFraction","0.5")
        .config("spark.shuffle.memoryFraction","0.3")

        // 序列化
        .config("spark.serializer","org.apache.spark.serializer.KryoSerializer")

        .getOrCreate()
        val maxIter = Config.maxIterations

    println("================================")
    println(s"Dataset : $dataset")
    println(s"Query   : $query")
    println(s"Mode    : $mode")
    println(s"Engine  : $engine")
    println("================================")

    IterationMetrics.reset()

    val start = System.currentTimeMillis()

    /** 加载图 */

    val graph =
      GraphLoader.loadGraph(spark, dataset, mode)

    graph.cache()

    /** 查询 → NFA */

    val rpq =
      QueryMapper.map(query)

    println(s"RPQ: $rpq")

    val ast =
      QueryParser.parse(rpq)

    println("=== AST ===")
    ASTPrinter.print(ast)

    val nfa =
      NFAConstructor.build(ast)

    NFAPrinter.print(nfa)

    /** 执行 RPQ */

    val result = engine match {
    
      case "naive" =>
        NaiveStateEngine.run(graph, nfa, maxIter)

      case "optimized" =>
        OptimizedEngine.run(graph, nfa, maxIter)

      case "frontier" =>
        FrontierEngine.run(graph, nfa, maxIter)

      case "hybrid" =>
        HybridEngine.run(graph, nfa, maxIter)

      case "labelindex" =>
        LabelIndexEngine.run(graph, nfa, maxIter)

      case "delta" => 
        DeltaEngine.run(graph, nfa, maxIter)

      case "async" =>
      
        val edgesTraversed =
          AsyncRPQEngine.run(dataset, nfa)
      
        val end = System.currentTimeMillis()
      
        println()
        println("Execution Time(ms): " + (end - start))
      
        spark.stop()

        val throughput =
          edgesTraversed.toDouble / ((end - start) / 1000.0)
        
        println("Throughput(edges/s): " + throughput)

        return

      case _ =>
        NaiveStateEngine.run(graph, nfa, maxIter)
    }

    /** 强制触发计算，防止 lineage 爆炸 */
    result.cache()
    result.vertices.count()

    /** 实验日志 */
    ExperimentLogger.log(
      dataset,
      mode,
      query,
      graph,
      result,
      nfa,
      start
    )

    /** Pregel统计 */

    IterationMetrics.print()
    FrontierStatistics.print()

    /** 分布式路径统计 */

    val stat =
      DistributedStatistics.compute(result)

    println()
    println("========= Distributed Metrics =========")

    val avgDepth =
      if(stat.pathCount == 0) 0
      else stat.totalDepth.toDouble / stat.pathCount

    val avgStates =
      if(stat.vertexCount == 0) 0
      else stat.totalStates.toDouble / stat.vertexCount

    println("Path count: " + stat.pathCount)
    println("Longest path: " + stat.maxDepth)
    println("Average path length: " + avgDepth)

    println()
    println("Avg states per vertex: " + avgStates)
    println("Max states per vertex: " + stat.maxStates)

    DepthHistogram.print()

    spark.stop()

  }

}