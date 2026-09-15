package metrics

import scala.collection.mutable.ArrayBuffer

object FrontierStatistics {

  private val frontierHistory =
    ArrayBuffer[Long]()

  private var currentFrontier: Long = 0

  def reset(): Unit = {

    frontierHistory.clear()
    currentFrontier = 0

  }

  /** 每个 active vertex 记录 */
  def record(): Unit = {

    currentFrontier += 1

  }

  /** 每轮结束记录 */
  def nextIteration(): Unit = {

    frontierHistory += currentFrontier
    currentFrontier = 0

  }

  def size: Int =
    frontierHistory.size

  def print(): Unit = {

    println()
    println("===== Frontier Statistics =====")
    println("iter frontier_size")

    for(i <- frontierHistory.indices){

      val size =
        frontierHistory(i)

      println(
        s"${i+1} $size"
      )

    }

  }

}