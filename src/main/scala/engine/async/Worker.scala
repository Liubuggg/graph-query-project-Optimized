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
    partitionManager:PartitionManager,
    nfa:NFA
) extends Runnable{

  @volatile private var running = true

  /*
   * (vertex , nfaState) -> depth
   */
  private val stateTable =
    mutable.Map[(Long,Int),Int]()

  /*
   * active vertex record
   */
  private val activeVertices =
    mutable.Set[Long]()

  /*
   * message batching
   */
  private val batcher =
    new MessageBatcher(
      AsyncConfig.BATCH_SIZE,
      router.send
    )

  override def run():Unit = {

    while(running){

      queue.pop() match{

        case None =>
          Thread.sleep(1)

        case Some(msg) =>
          process(msg)

      }

      batcher.flushAll()

      EpochManager.tick()

    }

    batcher.flushAll()

  }

  private def process(msg:AsyncMessage):Unit={

    val v = msg.vertex
    val q = msg.state
    val d = msg.depth

    val key = (v,q)

    val prev =
      stateTable.getOrElse(key,Int.MinValue)

    /*
     * dominated state pruning
     */
    if(d <= prev)
      return

    stateTable(key) = d

    /*
     * active vertex统计
     */
    if(!activeVertices.contains(v)){
      activeVertices += v
      IterationMetrics.active()
    }

    if(d > 0)
      DepthHistogram.record(d)

    edges.get(v) match{

      case None =>

      case Some(neigh) =>

        /*
         * LOCAL MESSAGE COMBINE
         */
        val buffer =
          mutable.Map[(Long,Int),Int]()

        neigh.foreach{

          case (label,dst) =>

            nfa.transitions.get(q) match{

              case None =>

              case Some(ts) =>

                ts.foreach{ t =>

                  if(t.label == label){

                    val nd = d + 1

                    if(StateControl.allow(nd)){

                      val closure =
                        nfa.epsilonClosure(Set(t.next))

                      closure.foreach{ ns =>

                        val k = (dst,ns)

                        val prevDepth =
                          buffer.getOrElse(k,Int.MinValue)

                        if(nd > prevDepth)
                          buffer(k) = nd

                      }

                    }

                  }

                }

            }

        }

        /*
         * SEND COMBINED MESSAGES
         */
        buffer.foreach{

          case ((dst,ns),nd) =>

            val message =
              AsyncMessage(dst,ns,nd)

            val targetWorker =
              partitionManager.workerOf(dst)

            if(targetWorker != id){

              NetworkSimulator.delay()
              simulateSerialization()

            }

            batcher.add(targetWorker,message)

            MessageCounter.increment()
            IterationMetrics.message()

        }

    }

  }

  /*
   * serialization simulation
   */
  private def simulateSerialization():Unit = {

    var i = 0
    var x = 0L

    while(i < 100){
      x += i
      i += 1
    }

  }

  def states =
    stateTable

  def hasWork:Boolean =
    !queue.isEmpty

  def stop():Unit =
    running = false

}