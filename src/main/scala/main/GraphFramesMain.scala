package main

import org.apache.spark.sql.SparkSession
import org.apache.spark.sql.functions._
import automaton._
import query._

object GraphFramesMain {

  def main(args: Array[String]): Unit = {

    if (args.length < 4) {
      println("Usage: dataset mode query maxDepth")
      sys.exit(1)
    }

    val dataset  = args(0)
    val mode     = args(1)
    val query    = args(2)
    val maxDepth = args(3).toInt

    val spark = SparkSession.builder()
      .appName("GraphFrames RPQ Engine (FINAL FIXED)")
      .master("local[4]")
      .config("spark.driver.memory","3g")
      .config("spark.executor.memory","3g")
      .getOrCreate()

    import spark.implicits._

    println("================================")
    println(s"Dataset : $dataset")
    println(s"Query   : $query")
    println(s"MaxDepth: $maxDepth")
    println("================================")

    val start = System.currentTimeMillis()

    // ===== Graph =====
    val edges = spark.read.textFile(dataset)
      .filter(line => !line.startsWith("#") && line.nonEmpty)
      .map { line =>
        val p = line.split("\\s+")
        (p(0).toLong, p(1).toLong, p(2))
      }.toDF("src","dst","label")
      .cache()

    val vertices = edges.select($"src".as("v"))
      .union(edges.select($"dst".as("v")))
      .distinct()
      .cache()

    val numVertices = vertices.count()
    val numEdges    = edges.count()

    // ===== RPQ =====
    val rpq = QueryMapper.map(query)
    println(s"RPQ: $rpq")

    val ast = QueryParser.parse(rpq)
    val nfa = NFAConstructor.build(ast)

    // ===== transitions =====
    val transDF = nfa.transitions.toSeq.flatMap {
      case (s, ts) => ts.map(t => (s, t.label, t.next))
    }.toDF("srcState","label","dstState")

    val trans = broadcast(transDF)

    // ===== 构造 states（修复点）=====
    val allStates =
      nfa.transitions.keys.toSet ++
      nfa.transitions.values.flatten.map(_.next).toSet +
      nfa.startState

    // ===== ε-closure 预计算 =====
    val closureMap = allStates.map { s =>
      s -> nfa.epsilonClosure(Set(s))
    }.toMap

    val closureDF = closureMap.toSeq.flatMap {
      case (s, set) => set.map(cs => (s, cs))
    }.toDF("state","closureState")

    val closure = broadcast(closureDF)

    val startStates = nfa.epsilonClosure(Set(nfa.startState))

    // ===== 初始化 =====
    var frontier = vertices.flatMap { row =>
      val v = row.getLong(0)
      startStates.map(s => (v, s, 0))
    }.toDF("v","state","depth").cache()

    var stateDF = frontier.cache()

    var iter = 0
    var totalMessages = 0L
    var globalMaxDepth = 0

    println()
    println("===== Iteration Metrics =====")
    println("iter messages activeVertices")

    // ===== iteration =====
    while (iter < maxDepth) {

      val nextRaw = frontier
        .join(edges, $"v" === $"src")
        .join(trans,
          $"state" === $"srcState" &&
          edges("label") === trans("label"))
        .select(
          $"dst".as("v"),
          $"dstState".as("state"),
          ($"depth" + 1).as("depth")
        )

      // ===== ε-closure（关键修复）=====
      val next = nextRaw
        .join(closure, Seq("state"))
        .select(
          $"v",
          $"closureState".as("state"),
          $"depth"
        )

      // ===== semi-naive =====
      val updates = next.as("new")
        .join(stateDF.as("old"),
          Seq("v","state"),
          "left_outer")
        .filter($"old.depth".isNull || $"new.depth" > $"old.depth")
        .select($"v", $"state", $"new.depth".as("depth"))
        .cache()

      val msgCount = updates.count()
      totalMessages += msgCount

      val active =
        updates.select("v").distinct().count()

      if (msgCount > 0) {
        val iterMax =
          updates.agg(max("depth")).first().getInt(0)
        if (iterMax > globalMaxDepth)
          globalMaxDepth = iterMax
      }

      println(s"${iter + 1} $msgCount $active")

      if (msgCount == 0) {
        iter = maxDepth
      } else {

        frontier = updates

        stateDF = stateDF.union(updates)
          .groupBy("v","state")
          .agg(max("depth").as("depth"))
          .cache()

        iter += 1
      }
    }

    val end = System.currentTimeMillis()

    val finalStates = nfa.finalStates

    val result = stateDF
      .filter($"state".isin(finalStates.toSeq:_*))

    val matchCount = result.count()

    println()
    println("========= Experiment Result =========")
    println(s"Vertices: $numVertices")
    println(s"Edges: $numEdges")
    println(s"Match vertices: $matchCount")
    println(s"Execution Time(ms): ${end - start}")
    println(s"Messages: $totalMessages")
    println(s"Max depth: $globalMaxDepth")
    println(s"State count: ${stateDF.count()}")
    println("================================")

    spark.stop()
  }
}