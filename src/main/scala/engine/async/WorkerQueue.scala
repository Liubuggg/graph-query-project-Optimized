package engine.async

import java.util.concurrent.LinkedBlockingQueue

class WorkerQueue {

  private val queue =
    new LinkedBlockingQueue[AsyncMessage]()

  def push(msg:AsyncMessage):Unit =
    queue.offer(msg)

  def pop():Option[AsyncMessage]={

    val m =
      queue.poll()

    if(m == null) None
    else Some(m)

  }

  def isEmpty:Boolean =
    queue.isEmpty

}