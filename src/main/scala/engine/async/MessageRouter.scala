package engine.async

class MessageRouter(
    queues: Array[WorkerQueue],
    partition: GraphPartition
) {

  def send(msg: AsyncMessage): Unit = {

    val worker =
      partition.workerOf(msg.vertex)

    queues(worker).push(msg)

  }

}