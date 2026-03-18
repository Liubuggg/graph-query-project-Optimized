package main

import org.apache.spark.sql.SparkSession
import utils.GraphLoader
import automaton.NFAConstructor
import engine.NaiveStateEngine
import engine.OptimizedEngine
import utils.ExperimentLogger
import query.QueryMapper

import query.QueryParser
import query.ASTPrinter
import automaton.NFAPrinter
import metrics.IterationMetrics

object Main {

  def main(args: Array[String]): Unit = {

    if (args.length < 7) {
      println("Usage: dataset mode engine query compression pruning msgopt")
      sys.exit(1)
    }

    val dataset = args(0)
    val mode    = args(1)
    val engine  = args(2)
    val query   = args(3)

    val useCompression = if (args.length > 4) args(4).toBoolean else false
    val usePruning     = if (args.length > 5) args(5).toBoolean else false
    val useMsgOpt      = if (args.length > 6) args(6).toBoolean else false

    val spark =
      SparkSession.builder()
        .appName("RPQ Engine")
        .master("local[2]")
        .config("spark.default.parallelism","4")
        .config("spark.sql.shuffle.partitions","4")
        .config("spark.serializer","org.apache.spark.serializer.KryoSerializer")
        .getOrCreate()

    println("================================")
    println(s"Dataset : $dataset")
    println(s"Query   : $query")
    println(s"Mode    : $mode")
    println(s"Engine  : $engine")
    println(s"Compression: $useCompression")
    println(s"Pruning    : $usePruning")
    println(s"MsgOpt     : $useMsgOpt")
    println("================================")

    val start = System.currentTimeMillis()

    /** 加载图 */
    val graph = GraphLoader.loadGraph(spark, dataset, mode)

    /** 查询 → NFA */
    val rpq = QueryMapper.map(query)
    println(s"RPQ: $rpq")

    val ast = QueryParser.parse(rpq)

    println("=== AST ===")
    ASTPrinter.print(ast)

    val nfa = NFAConstructor.build(ast)
    NFAPrinter.print(nfa)

    /** 执行 RPQ */
    val result = engine match {

      case "naive" =>
        println("Running NaiveStateEngine...")
        NaiveStateEngine.run(graph, nfa)

      case "optimized" =>
        println("Running OptimizedEngine...")
        OptimizedEngine.run(
          graph,
          nfa,
          useCompression,
          usePruning,
          useMsgOpt
        )

      case _ =>
        println(s"Unknown engine: $engine, fallback to naive")
        NaiveStateEngine.run(graph, nfa)
    }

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

    spark.stop()

    /** 必须在 main 内 */
    IterationMetrics.print()
  }

}