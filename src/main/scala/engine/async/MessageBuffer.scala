package engine.async

import scala.collection.mutable

class MessageBuffer {

  private val buf =
    mutable.ArrayBuffer[AsyncMessage]()

  def add(m: AsyncMessage): Unit = {
    buf += m
  }

  def messages: Seq[AsyncMessage] = {
    buf
  }

  def clear(): Unit = {
    buf.clear()
  }

  def nonEmpty: Boolean = {
    buf.nonEmpty
  }

}