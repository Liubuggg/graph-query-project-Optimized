package engine.async

import scala.collection.mutable

class MessageBatcher(
    batchSize:Int,
    sendFunc:(Int,AsyncMessage)=>Unit
){

  private val buffer =
    mutable.Map[Int,mutable.ListBuffer[AsyncMessage]]()

  def add(worker:Int,msg:AsyncMessage):Unit={

    val list =
      buffer.getOrElseUpdate(
        worker,
        mutable.ListBuffer()
      )

    list += msg

    if(list.size >= batchSize)
      flush(worker)

  }

  def flush(worker:Int):Unit={

    buffer.get(worker) match{

      case None =>

      case Some(list) =>

        list.foreach{ m =>
          sendFunc(worker,m)
        }

        list.clear()

    }

  }

  /*
   * flush all buffers
   * return number of messages sent
   */
  def flushAll():Int={

    var total = 0

    buffer.foreach{ case (worker,list) =>

      list.foreach{ m =>
        sendFunc(worker,m)
      }

      total += list.size

      list.clear()

    }

    total

  }

}