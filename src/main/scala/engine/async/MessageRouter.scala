package engine.async

class MessageRouter(
  workers:Array[Worker]
){

  def route():Boolean={

    var sent=false

    for(w <- workers){

      for((target,msgs) <- w.outgoing){

        val worker = workers(target)

        msgs.foreach(worker.enqueue)

        msgs.clear()

        sent=true
      }

    }

    sent
  }

}