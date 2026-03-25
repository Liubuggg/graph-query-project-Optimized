package metrics

import scala.collection.mutable

object DepthHistogram {

  private val histogram =
    mutable.Map[Int, Long]()

  def reset(): Unit = {
    histogram.clear()
  }

  def record(depth: Int): Unit = {

    val prev =
      histogram.getOrElse(depth, 0L)

    histogram(depth) = prev + 1
  }

  def print(): Unit = {

    println()
    println("===== Depth Histogram =====")
    println("depth count")

    histogram
      .toSeq
      .sortBy(_._1)
      .foreach {

        case (depth, count) =>
          println(depth + " " + count)

      }
  }

}