package semantics

import automaton.{NFA, NFAConstructor}
import engine.{
  DeltaEngine,
  FrontierEngine,
  GraphXAllPairsResult,
  HybridEngine,
  LabelIndexEngine,
  NaiveStateEngine,
  OptimizedEngine
}
import gpu.{GpuEngineConfig, GpuGraphLoader, GpuRPQEngine}
import org.apache.spark.graphx.{Edge, Graph}
import org.apache.spark.sql.SparkSession
import org.apache.spark.sql.functions.col
import query._

/**
 * 不依赖第三方测试框架的 RPQ 语义回归检查。
 *
 * 运行方式：sbt "Test / runMain semantics.RPQSemanticChecks"
 * 每个答案都来自可以人工枚举的小图，用来防止 CPU/GPU 主线再次退化成
 * “只统计目标顶点”或“按更大深度重复传播”的旧语义。
 */
object RPQSemanticChecks {

  private val optimized = GpuEngineConfig.fromName("optimized")

  def main(args: Array[String]): Unit = {
    checkParser()
    checkQueryMapper()
    checkNfaLanguage()

    val spark = SparkSession.builder()
      .appName("RPQ semantic checks")
      .master("local[2]")
      .config("spark.sql.shuffle.partitions", "2")
      .config("spark.ui.enabled", "false")
      .getOrCreate()

    spark.sparkContext.setLogLevel("WARN")

    try {
      assertThrows[IllegalArgumentException](
        GpuGraphLoader.loadEdges(spark, "/unused", "unlabeled")
      )
      checkAllPairsEngine(spark)
      println("全部 RPQ 语义检查通过。")
    } finally {
      spark.stop()
    }
  }

  private def checkParser(): Unit = {
    assert(QueryParser.parse("a") == Label("a"))
    assert(QueryParser.parse("a+") == Plus(Label("a")))
    assert(QueryParser.parse("a*") == Star(Label("a")))
    assert(QueryParser.parse("ab") == Concat(Label("a"), Label("b")))
    assert(QueryParser.parse("a|b") == Union(Label("a"), Label("b")))
    assert(
      QueryParser.parse("a|bc") ==
        Union(Label("a"), Concat(Label("b"), Label("c")))
    )

    Seq("", "a)", "a|", "a**", "()", "a\\*").foreach { invalid =>
      assertThrows[IllegalArgumentException](QueryParser.parse(invalid))
    }
  }

  private def checkQueryMapper(): Unit = {
    assert(QueryMapper.map("/data/lubm_graph.txt", "Q1") == "((b|e)+(a|d))+")
    assert(QueryMapper.map("/data/livejournal_graph.txt", "q1") == "b+")
    assert(QueryMapper.map("/data/patents_graph.txt", "Q1") == "(c)+")
    assert(QueryMapper.map("/data/custom.txt", "a|b") == "a|b")
    assertThrows[IllegalArgumentException](
      QueryMapper.map("/data/custom.txt", "Q1")
    )
    assertThrows[IllegalArgumentException](
      QueryMapper.map("/data/lubm_graph.txt", "Q9")
    )

    // 三套数据集的全部预定义查询都必须能被严格解析并构造成 NFA。
    Seq(
      "/data/lubm_graph.txt",
      "/data/livejournal_graph.txt",
      "/data/patents_graph.txt"
    ).foreach { dataset =>
      (1 to 8).foreach { number =>
        val expression = QueryMapper.map(dataset, s"Q$number")
        NFAConstructor.build(QueryParser.parse(expression))
      }
    }
  }

  private def checkNfaLanguage(): Unit = {
    assert(accepts("a", Seq("a")))
    assert(!accepts("a", Seq.empty))
    assert(accepts("a+", Seq("a", "a")))
    assert(!accepts("a+", Seq.empty))
    assert(accepts("a*", Seq.empty))
    assert(accepts("ab", Seq("a", "b")))
    assert(!accepts("ab", Seq("a")))
    assert(accepts("a|b", Seq("b")))
    assert(!accepts("a|b", Seq("c")))
  }

  private def checkAllPairsEngine(spark: SparkSession): Unit = {
    checkPairs(
      spark,
      "a",
      Seq((1L, 2L, "a"), (3L, 4L, "b")),
      Set((1L, 2L)),
      "单标签 a"
    )

    val chain = Seq((1L, 2L, "a"), (2L, 3L, "a"), (3L, 4L, "b"))
    checkPairs(
      spark,
      "a+",
      chain,
      Set((1L, 2L), (1L, 3L), (2L, 3L)),
      "正闭包 a+"
    )
    checkPairs(
      spark,
      "a*",
      chain,
      Set(
        (1L, 1L), (2L, 2L), (3L, 3L), (4L, 4L),
        (1L, 2L), (1L, 3L), (2L, 3L)
      ),
      "星闭包 a* 与空路径"
    )

    checkPairs(
      spark,
      "ab",
      Seq((1L, 2L, "a"), (2L, 3L, "b"), (1L, 4L, "b")),
      Set((1L, 3L)),
      "连接 ab"
    )
    checkPairs(
      spark,
      "a|b",
      Seq((1L, 2L, "a"), (1L, 3L, "b"), (1L, 4L, "c")),
      Set((1L, 2L), (1L, 3L)),
      "并集 a|b"
    )
    checkPairs(
      spark,
      "a+",
      Seq((1L, 1L, "a"), (1L, 2L, "a")),
      Set((1L, 1L), (1L, 2L)),
      "带环图自然收敛"
    )
    checkPairs(
      spark,
      "ab",
      Seq((1L, 2L, "a"), (3L, 4L, "b")),
      Set.empty,
      "不可达图"
    )
    checkPairs(
      spark,
      "a",
      Seq((1L, 2L, "a"), (1L, 2L, "a")),
      Set((1L, 2L)),
      "重复边采用集合答案语义"
    )
    checkPairs(
      spark,
      "ab",
      Seq(
        (1L, 2L, "a"), (1L, 3L, "a"),
        (2L, 4L, "b"), (3L, 4L, "b")
      ),
      Set((1L, 4L)),
      "多条路径到达同一状态"
    )
    checkPairs(
      spark,
      "a",
      Seq((1L, 3L, "a"), (2L, 3L, "a")),
      Set((1L, 3L), (2L, 3L)),
      "多起点同终点仍保留两个答案对"
    )

    // 不改变 maxIterations 的截断机制，但必须把“不完整”状态暴露出来。
    val cappedGraph = Graph.fromEdges(
      spark.sparkContext.parallelize(Seq(Edge(1L, 2L, "a"))),
      0
    )
    val cappedNfa = NFAConstructor.build(QueryParser.parse("a"))
    runAllGraphXEngines(cappedGraph, cappedNfa, maxIter = 0).foreach { result =>
      assert(!result.converged, s"${result.engineName} maxIter=0 不应报告为已经收敛")
      result.graph.unpersist(blocking = false)
    }
  }

  private def checkPairs(
      spark: SparkSession,
      query: String,
      inputEdges: Seq[(Long, Long, String)],
      expected: Set[(Long, Long)],
      clue: String
  ): Unit = {
    import spark.implicits._

    val edges = inputEdges.toDF("src", "dst", "label")
    val vertices = GpuGraphLoader.buildVertices(edges)
    val nfa = NFAConstructor.build(QueryParser.parse(query))
    val result = GpuRPQEngine.run(
      spark,
      edges,
      vertices,
      nfa,
      maxIterations = 20,
      optimized
    )

    try {
      val dataframeAnswers = result.states
        .filter(col("state").isin(nfa.finalStates.toSeq: _*))
        .select("source", "v", "depth")
        .collect()
        .map(row => ((row.getLong(0), row.getLong(1)), row.getInt(2)))
        .groupBy(_._1)
        .map { case (pair, paths) => pair -> paths.map(_._2).min }

      val graphXEdges = spark.sparkContext.parallelize(
        inputEdges.map { case (src, dst, label) => Edge(src, dst, label) }
      )
      val graphXInput = Graph.fromEdges(graphXEdges, 0)
      val graphXResults = runAllGraphXEngines(graphXInput, nfa, maxIter = 20)

      assert(
        dataframeAnswers.keySet == expected,
        s"$clue: expected=$expected, DataFrame=${dataframeAnswers.keySet}"
      )
      assert(result.converged, s"$clue: 小图应在 20 轮内自然收敛")

      graphXResults.foreach { graphXResult =>
        val graphXAnswers = collectAnswers(graphXResult, nfa)
        assert(
          graphXAnswers == dataframeAnswers,
          s"$clue: GraphX ${graphXResult.engineName}=$graphXAnswers, " +
            s"DataFrame=$dataframeAnswers"
        )
        assert(
          graphXResult.converged,
          s"$clue: GraphX ${graphXResult.engineName} 应在 20 轮内自然收敛"
        )
        graphXResult.graph.unpersist(blocking = false)
      }
    } finally {
      result.states.unpersist()
      vertices.unpersist()
    }
  }

  private def runAllGraphXEngines(
      graph: Graph[Int, String],
      nfa: NFA,
      maxIter: Int
  ): Seq[GraphXAllPairsResult] = Seq(
    NaiveStateEngine.run(graph, nfa, maxIter),
    LabelIndexEngine.run(graph, nfa, maxIter),
    DeltaEngine.run(graph, nfa, maxIter),
    FrontierEngine.run(graph, nfa, maxIter),
    HybridEngine.run(graph, nfa, maxIter),
    OptimizedEngine.run(graph, nfa, maxIter)
  )

  private def collectAnswers(
      result: GraphXAllPairsResult,
      nfa: NFA
  ): Map[(Long, Long), Int] = {
    result.graph.vertices
      .flatMap { case (target, state) =>
        state.states.iterator.collect {
          case ((source, nfaState), depth) if nfa.finalStates.contains(nfaState) =>
            ((source, target), depth)
        }
      }
      .reduceByKey((left, right) => math.min(left, right))
      .collect()
      .toMap
  }

  private def accepts(query: String, labels: Seq[String]): Boolean = {
    val nfa: NFA = NFAConstructor.build(QueryParser.parse(query))
    val endStates = labels.foldLeft(nfa.epsilonClosure(Set(nfa.startState))) {
      case (states, label) =>
        val next = states.flatMap { state =>
          nfa.transitions
            .getOrElse(state, Set.empty)
            .filter(_.label == label)
            .map(_.next)
        }
        nfa.epsilonClosure(next)
    }
    endStates.exists(nfa.finalStates.contains)
  }

  private def assertThrows[T <: Throwable: Manifest](body: => Any): Unit = {
    val expectedClass = manifest[T].runtimeClass
    try {
      body
      throw new AssertionError(s"预期抛出 ${expectedClass.getSimpleName}，但没有抛出异常")
    } catch {
      case error if expectedClass.isInstance(error) =>
      case error: Throwable => throw error
    }
  }
}
