package engine.async

import scala.collection.mutable

class WorkerQueue {

  private val q =
    new mutable.Queue[AsyncMessage]()

  def enqueue(m: AsyncMessage): Unit = {
    q.enqueue(m)
  }

  def dequeue(): AsyncMessage = {
    q.dequeue()
  }

  def nonEmpty: Boolean = {
    q.nonEmpty
  }

}