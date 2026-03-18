package metrics

object IterationMetrics {

  private var data = List[(Int, Long, Long)]()

  def record(iter: Int, messages: Long, active: Long): Unit = {

    data = data :+ (iter, messages, active)

  }

  def print(): Unit = {

    println("\n===== Iteration Metrics =====")

    data.foreach { case (i, m, a) =>

      println(s"iteration=$i messages=$m activeVertices=$a")

    }

  }

}