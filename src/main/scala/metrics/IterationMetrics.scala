package metrics

import scala.collection.mutable.ArrayBuffer

object IterationMetrics {

  private var currentActive: Long = 0
  private var currentMessages: Long = 0

  private val activeHistory =
    ArrayBuffer[Long]()

  private val messageHistory =
    ArrayBuffer[Long]()

  def reset(): Unit = {

    currentActive = 0
    currentMessages = 0

    activeHistory.clear()
    messageHistory.clear()

  }

  def active(): Unit = {
    currentActive += 1
  }

  def message(): Unit = {
    currentMessages += 1
  }

  def nextIteration(): Unit = {

    activeHistory += currentActive
    messageHistory += currentMessages

    currentActive = 0
    currentMessages = 0

  }

  def size: Int =
    activeHistory.size

  def print(): Unit = {

    println()
    println("===== Iteration Metrics =====")
    println("iter messages activeVertices")

    for(i <- activeHistory.indices){

      val msg =
        messageHistory(i)

      val act =
        activeHistory(i)

      println(
        s"${i+1} $msg $act"
      )

    }

  }

}