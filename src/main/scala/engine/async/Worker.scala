package engine.async

import scala.collection.mutable
import automaton.NFA

class Worker(
  val id:Int,
  nfa:NFA,
  partition:GraphPartition
){

  val queue =
    new mutable.Queue[AsyncMessage]()

  val stateTable =
    mutable.Map[(Long,Int),Int]()

  val outgoing =
    mutable.Map[Int,mutable.ArrayBuffer[AsyncMessage]]()

  def enqueue(m:AsyncMessage):Unit={
    queue.enqueue(m)
  }

  def process(
      adj:Map[Long,Map[String,Array[Long]]]
  ):Unit={

    while(queue.nonEmpty){

      val m = queue.dequeue()

      val key = (m.vertex,m.state)

      val old =
        stateTable.getOrElse(key,-1)

      if(m.depth <= old) return

      stateTable(key) = m.depth

      val edges =
        adj.getOrElse(m.vertex,Map())

      for((label,targets) <- edges){

        val nextStates =
          nfa.transitions
            .getOrElse(m.state, Seq())
            .filter(_.label == label)
            .map(_.next)

        for(q2 <- nextStates){
          for(v2 <- targets){

            val msg =
              AsyncMessage(v2,q2,m.depth+1)

            val wid =
              partition.getWorker(v2)

            val buf =
              outgoing.getOrElseUpdate(
                wid,
                mutable.ArrayBuffer()
              )

            buf += msg
          }
        }

      }

    }

  }

}