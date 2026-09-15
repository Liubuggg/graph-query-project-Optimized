package engine.async

class MessageRouter(
    queues:Array[WorkerQueue],
    partition:GraphPartition
){

  def send(worker:Int,msg:AsyncMessage):Unit={
    queues(worker).push(msg)
  }

  def route(msg:AsyncMessage):Unit={

    val worker =
      partition.workerOf(msg.vertex)

    queues(worker).push(msg)

  }

}