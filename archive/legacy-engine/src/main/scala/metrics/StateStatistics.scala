package metrics

import model.VertexState

object StateStatistics {

  private var totalStates: Long = 0
  private var vertices: Long = 0
  private var maxStates: Int = 0

  def reset(): Unit = {

    totalStates = 0
    vertices = 0
    maxStates = 0

  }

  def record(vs: VertexState): Unit = {

    val size =
      vs.states.size

    totalStates += size
    vertices += 1

    if(size > maxStates)
      maxStates = size

  }

  def print(): Unit = {

    val avg =
      if(vertices == 0) 0
      else totalStates.toDouble / vertices

    println()
    println("===== State Statistics =====")

    println("Avg states per vertex: " + avg)
    println("Max states per vertex: " + maxStates)

  }

}