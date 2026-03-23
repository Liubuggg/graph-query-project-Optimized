package metrics

object IterationMetrics {

  private var data = List[(Int, Long, Long)]()

  def record(iter: Int, messages: Long, active: Long): Unit = {

    data = data :+ (iter, messages, active)

  }

  def print(): Unit = {
  
    println("\n===== Iteration Metrics =====")
    println("iter\tmessages\tactiveVertices")

    data.foreach { case (i, m, a) =>
      println(s"$i\t$m\t$a")
    }

  }

  def size: Int = data.size

  def reset(): Unit = {
    data = List()
  }

}
