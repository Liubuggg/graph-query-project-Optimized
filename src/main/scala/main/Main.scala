package main

import org.apache.spark.sql.SparkSession
import utils.GraphLoader
import automaton.NFAConstructor
import query.QueryMapper
import engine.NaiveStateEngine
import engine.DeltaEngine
import engine.OptimizedEngine
import engine.FrontierEngine
import engine.HybridEngine
import query.QueryParser
import query.ASTPrinter
import automaton.NFAPrinter
import config.Config
import engine.LabelIndexEngine
import engine.async.AsyncRPQEngine
import utils.AllPairsExperimentLogger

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

    // master 由 spark-submit 决定，避免提交到实验室集群后仍被锁死在本地模式。
    spark.sparkContext.setLogLevel("WARN")
    val maxIter = Config.maxIterations

    println("================================")
    println(s"Dataset : $dataset")
    println(s"Query   : $query")
    println(s"Mode    : $mode")
    println(s"Engine  : $engine")
    println("================================")

    val start = System.currentTimeMillis()

    /** 加载图 */

    val graph =
      GraphLoader.loadGraph(spark, dataset, mode)

    graph.cache()

    /** 查询 → NFA */

    val rpq =
      QueryMapper.map(dataset, query)

    println(s"RPQ: $rpq")

    val ast =
      QueryParser.parse(rpq)

    println("=== AST ===")
    ASTPrinter.print(ast)

    val nfa =
      NFAConstructor.build(ast)

    NFAPrinter.print(nfa)

    /**
     * 已迁移的 GraphX 引擎共用标准 all-pairs 状态与统计，避免优化版和
     * 正确性基线出现不同的结果口径。
     */
    val allPairsResult = engine match {
      case "naive"     => NaiveStateEngine.run(graph, nfa, maxIter)
      case "labelindex" => LabelIndexEngine.run(graph, nfa, maxIter)
      case "delta"      => DeltaEngine.run(graph, nfa, maxIter)
      case "frontier"   => FrontierEngine.run(graph, nfa, maxIter)
      case "hybrid"     => HybridEngine.run(graph, nfa, maxIter)
      case "optimized"  => OptimizedEngine.run(graph, nfa, maxIter)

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

      case other =>
        throw new IllegalArgumentException(s"未知引擎：$other")
    }

    // 所有同步 GraphX 引擎必须经过同一个结果物化和统计入口。
    allPairsResult.graph.cache()
    allPairsResult.graph.vertices.count()

    AllPairsExperimentLogger.log(
      dataset,
      query,
      graph,
      allPairsResult,
      nfa,
      start
    )

    allPairsResult.graph.unpersist(blocking = false)
    graph.unpersist(blocking = false)
    spark.stop()

  }

}
