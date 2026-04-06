package engine.async

import scala.collection.mutable

class WorkerQueue {

  private val queue =
    new mutable.Queue[AsyncMessage]()

  def push(msg:AsyncMessage):Unit = synchronized{

    queue.enqueue(msg)

  }

  def pop():Option[AsyncMessage] = synchronized{

    if(queue.nonEmpty)
      Some(queue.dequeue())
    else
      None

  }

  def isEmpty:Boolean = synchronized{

    queue.isEmpty

  }

  def size:Int = synchronized{

    queue.size

  }

}