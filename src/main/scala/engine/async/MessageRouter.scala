package engine.async

class MessageRouter(
    queues:Array[WorkerQueue],
    partition:GraphPartition
){

  /*
   * routing with explicit worker id
   */
  def send(worker:Int,msg:AsyncMessage):Unit={
    queues(worker).push(msg)
  }

  /*
   * routing by vertex id
   */
  def route(msg:AsyncMessage):Unit={

    val worker =
      partition.workerOf(msg.vertex)

    queues(worker).push(msg)

  }

}