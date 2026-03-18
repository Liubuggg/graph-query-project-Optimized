package util

object IterationStats {

  private var iteration = 0

  def next(): Unit = {
    iteration += 1
    println(s"Iteration: $iteration")
  }

  def reset(): Unit = {
    iteration = 0
  }

}