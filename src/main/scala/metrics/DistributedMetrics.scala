package metrics

import scala.collection.mutable

object DistributedMetrics {

  private var localMessages:Long = 0
  private var remoteMessages:Long = 0

  private val workerLoad =
    mutable.Map[Int,Long]()

  private val maxQueue =
    mutable.Map[Int,Int]()

  def recordLocal():Unit = synchronized {
    localMessages += 1
  }

  def recordRemote():Unit = synchronized {
    remoteMessages += 1
  }

  def recordWork(worker:Int):Unit = synchronized {

    val prev =
      workerLoad.getOrElse(worker,0L)

    workerLoad(worker) = prev + 1

  }

  def recordQueue(worker:Int,size:Int):Unit = synchronized {

    val prev =
      maxQueue.getOrElse(worker,0)

    if(size > prev)
      maxQueue(worker) = size

  }

  def print():Unit={

    println("---- Communication ----")
    println("Local Messages: " + localMessages)
    println("Remote Messages: " + remoteMessages)

    val networkCost =
      remoteMessages * 1.0

    println("Estimated Network Cost: " + networkCost)

    println()

    println("---- Worker Load ----")

    workerLoad
      .toSeq
      .sortBy(_._1)
      .foreach{ case (w,l) =>

        println("Worker " + w + " load: " + l)

      }

    val loads =
      workerLoad.values

    if(loads.nonEmpty){

      val avg =
        loads.sum.toDouble / loads.size

      val max =
        loads.max

      val imbalance =
        max / avg

      println("Load imbalance: " + imbalance)

    }

    println()

    println("---- Queue Stats ----")

    maxQueue
      .toSeq
      .sortBy(_._1)
      .foreach{ case (w,s) =>

        println("Worker " + w + " max queue: " + s)

      }

  }

  def reset():Unit={

    localMessages = 0
    remoteMessages = 0

    workerLoad.clear()
    maxQueue.clear()

  }

}