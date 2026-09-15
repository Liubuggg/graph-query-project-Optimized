package engine.async

import scala.collection.mutable

class MessageBuffer {

  private val buffers =
    mutable.Map[Int, mutable.ListBuffer[AsyncMessage]]()

  def add(worker:Int,msg:AsyncMessage): Unit = {

    val list =
      buffers.getOrElseUpdate(worker, mutable.ListBuffer())

    list += msg

  }

  def drain(): Map[Int,List[AsyncMessage]] = {

    val result =
      buffers.map{case (k,v)=>k->v.toList}.toMap

    buffers.clear()

    result
  }

}