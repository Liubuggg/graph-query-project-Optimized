package engine.async

import scala.collection.mutable

class WorkerQueue {

  private val queue =
    new mutable.Queue[AsyncMessage]()

  def push(msg: AsyncMessage): Unit =
    queue.enqueue(msg)

  def pop(): Option[AsyncMessage] =
    if(queue.nonEmpty) Some(queue.dequeue())
    else None

  def isEmpty: Boolean =
    queue.isEmpty

}