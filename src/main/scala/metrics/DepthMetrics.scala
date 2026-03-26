package metrics

import model.VertexState

object DepthStatistics {

  private var maxDepth: Int = 0
  private var totalDepth: Long = 0
  private var count: Long = 0

  def reset(): Unit = {
    maxDepth = 0
    totalDepth = 0
    count = 0
  }

  // 只统计 frontier
  def recordFrontier(vs: VertexState): Unit = {

    vs.frontier.foreach {

      case (_,depth) =>

        if(depth > maxDepth)
          maxDepth = depth

        totalDepth += depth
        count += 1

    }

  }

  def print(): Unit = {

    val avg =
      if(count == 0) 0
      else totalDepth.toDouble / count

    println("Max depth: " + maxDepth)
    println("Avg depth: " + avg)

  }

}