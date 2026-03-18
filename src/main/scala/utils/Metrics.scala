package utils

/**
 * 实验指标统计
 */
object Metrics {

  def printMetrics(
      start: Long,
      end: Long,
      matchCount: Long
  ): Unit = {

    val time = end - start

    println("Execution Time(ms): " + time)
    println("Match vertices: " + matchCount)
  }

}