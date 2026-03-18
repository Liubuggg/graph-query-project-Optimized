package utils

import org.apache.spark.graphx._
import model._
import automaton.NFA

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
          v.states.exists(nfa.finalStates.contains)
        }
        .count()

    val activeVertices =
      result.vertices.count()

    val end = System.currentTimeMillis()

    println(s"Vertices: $vertices")
    println(s"Edges: $edges")
    println(s"Match vertices: $matchVertices")
    println(s"Active vertices: $activeVertices")

    println(s"Pregel message updates: ${MessageCounter.get()}")

    println(s"Execution Time(ms): ${end - startTime}")

    println("Sample Results:")

    result.vertices.take(5).foreach(println)
  }

}