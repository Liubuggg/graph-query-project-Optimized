package utils

import org.apache.spark.graphx._
import model._
import automaton.NFA
import metrics.IterationMetrics

object ExperimentLogger {

  def log(
      dataset: String,
      mode: String,
      query: String,
      graph: Graph[Int, String],
      result: Graph[VertexState, String],
      nfa: NFA,
      startTime: Long
  ): Unit = {

    val vertices = graph.vertices.count()
    val edges = graph.edges.count()

    val matchVertices =
      result.vertices
        .filter { case (_, v) =>
          v.states.keys.exists(s => nfa.finalStates.contains(s))
        }
        .count()

    val depths =
      result.vertices
        .flatMap(_._2.states.values)

    val maxDepth =
      if(depths.isEmpty()) 0 else depths.max()

    val avgDepth =
      if(depths.isEmpty()) 0
      else depths.sum().toDouble / depths.count()

    val end = System.currentTimeMillis()

    val msgCount =
      if (Metrics.messageCount != null)
        Metrics.messageCount.value
      else
        MessageCounter.get()
      

    println()
    println("========= Experiment Result =========")

    println(s"Vertices: $vertices")
    println(s"Edges: $edges")
    println(s"Match vertices: $matchVertices")

    println(s"Iterations: ${IterationMetrics.size}")
    println(s"Messages: $msgCount")
    println(s"Execution Time(ms): ${end - startTime}")

    println(s"Max depth: $maxDepth")
    println(s"Avg depth: $avgDepth")
    
        /*
     * ===============================
     * State statistics
     * ===============================
     */
    
    val totalStates =
      result.vertices
        .map{ case (_,v) => v.states.size }
        .sum()
    
    val avgStates =
      totalStates.toDouble / vertices
    
    val maxStates =
      result.vertices
        .map{ case (_,v) => v.states.size }
        .max()
    
    println()
    println("===== State Statistics =====")
    
    println(s"Total states: $totalStates")
    println(s"Avg states per vertex: $avgStates")
    println(s"Max states per vertex: $maxStates")
    
    
    /*
     * ===============================
     * Traversal selectivity
     * ===============================
     */
    
    val selectivity =
      matchVertices.toDouble / vertices
    
    println()
    println("Traversal selectivity: " + selectivity)
    
    
    /*
     * ===============================
     * Throughput
     * ===============================
     */
    
    val seconds =
      (end - startTime) / 1000.0
    
    val throughput =
      edges.toDouble / seconds
    
    println(s"Throughput(edges/s): $throughput")
    
    
    /*
     * ===============================
     * Memory usage
     * ===============================
     */
    
    val runtime = Runtime.getRuntime
    
    val memory =
      (runtime.totalMemory - runtime.freeMemory) / 1024 / 1024
    
    println(s"Memory Usage(MB): $memory")

  }

}