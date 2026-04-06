package engine.async

import automaton.NFA
import optimization.StateControl
import utils.MessageCounter
import metrics.DepthHistogram
import metrics.IterationMetrics

import scala.collection.mutable

class Worker(
    id:Int,
    edges:Map[Long,List[(String,Long)]],
    queue:WorkerQueue,
    router:MessageRouter,
    nfa:NFA
) extends Runnable{

  @volatile private var running = true

  private val stateTable =
    mutable.Map[(Long,Int),Int]()

  override def run():Unit = {

    while(running){

      queue.pop() match {

        case None =>
          Thread.sleep(1)

        case Some(msg) =>

          process(msg)

      }

    }

  }

  private def process(msg:AsyncMessage):Unit={

    val v = msg.vertex
    val q = msg.state
    val d = msg.depth

    val key = (v,q)

    val prev =
      stateTable.getOrElse(key,Int.MinValue)

    if(d <= prev)
      return

    stateTable(key) = d

    if(d > 0)
      DepthHistogram.record(d)

    IterationMetrics.active()

    edges.get(v) match {

      case None =>

      case Some(neigh) =>

        neigh.foreach {

          case (label,dst) =>

            nfa.transitions.get(q) match {

              case None =>

              case Some(ts) =>

                ts.foreach { t =>

                  if(t.label == label){

                    val nd = d + 1

                    if(StateControl.allow(nd)){

                      val closure =
                        nfa.epsilonClosure(Set(t.next))

                      closure.foreach { ns =>

                        router.send(
                          AsyncMessage(dst,ns,nd)
                        )

                        MessageCounter.increment()
                        IterationMetrics.message()

                      }

                    }

                  }

                }

            }

        }

    }

  }

  def states =
    stateTable

  def hasWork:Boolean =
    !queue.isEmpty

  def stop():Unit =
    running = false

}