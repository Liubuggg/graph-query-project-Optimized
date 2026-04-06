package engine.async

import metrics.IterationMetrics

class Coordinator(
    workers:Array[Worker]
){

  def run():Unit = {

    var running = true

    while(running){

      running = false

      IterationMetrics.nextIteration()

      workers.foreach{ w =>

        var continue = true

        while(continue){

          continue = w.step()

          if(continue){
            IterationMetrics.active()
            running = true
          }

        }

      }

    }

  }

}