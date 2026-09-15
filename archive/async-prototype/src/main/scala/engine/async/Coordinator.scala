package engine.async

import metrics.IterationMetrics

class Coordinator(
    workers:Array[Worker]
){

  private val detector =
    new TerminationDetector(workers)

  def run():Unit = {

    val threads =
      workers.map(w => new Thread(w))

    threads.foreach(_.start())

    while(detector.active){

      Thread.sleep(100)

      IterationMetrics.nextIteration()

    }

    workers.foreach(_.stop())

    threads.foreach(_.join())

  }

}