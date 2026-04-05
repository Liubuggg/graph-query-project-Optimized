package engine.async

class MessageRouter(
  workers: Array[Worker]
) {

  def route(
      target: Int,
      msg: AsyncMessage
  ): Unit = {

    workers(target).enqueue(msg)

  }

}