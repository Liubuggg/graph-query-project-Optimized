package engine.async

import metrics.IterationMetrics

class Coordinator(
    workers:Array[Worker]
){

  def run():Unit = {

    val threads =
      workers.map(w => new Thread(w))

    threads.foreach(_.start())

    var running = true

    while(running){

      Thread.sleep(100)

      IterationMetrics.nextIteration()

      running =
        workers.exists(_.hasWork)

    }

    workers.foreach(_.stop())

    threads.foreach(_.join())

  }

}