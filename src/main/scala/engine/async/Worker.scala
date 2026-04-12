package engine.async

import automaton.NFA
import optimization.StateControl
import utils.MessageCounter
import metrics.DepthHistogram
import metrics.IterationMetrics
import metrics.DistributedMetrics

import scala.collection.mutable
import java.util.concurrent.atomic.AtomicLong

class Worker(
    id:Int,
    edges:Map[Long,List[(String,Long)]],
    queue:WorkerQueue,
    router:MessageRouter,
    partitionManager:PartitionManager,
    nfa:NFA
) extends Runnable{

  @volatile private var running = true

  private val stateTable =
    mutable.Map[(Long,Int),Int]()

  private val activeVertices =
    mutable.Set[Long]()

  private val batcher =
    new MessageBatcher(
      AsyncConfig.BATCH_SIZE,
      router.send
    )

  /* =========================
     Traversed edges counter
     ========================= */

  import Worker.edgeCounter

  override def run():Unit = {

    var idleRounds = 0

    while(running){

      DistributedMetrics.recordQueue(id,queue.size)

      queue.pop() match{

        case None =>

          idleRounds += 1

          if(idleRounds > 10){
            batcher.flushAll()
            idleRounds = 0
          }

          Thread.sleep(1)

        case Some(msg) =>

          idleRounds = 0
          process(msg)

      }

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

    if(d <= prev)
      return

    stateTable(key) = d

    DistributedMetrics.recordWork(id)

    if(!activeVertices.contains(v)){
      activeVertices += v
      IterationMetrics.active()
    }

    if(d > 0)
      DepthHistogram.record(d)

    edges.get(v) match{

      case None =>

      case Some(neigh) =>

        val buffer =
          mutable.Map[(Long,Int),Int]()

        neigh.foreach{

          case (label,dst) =>

            /* Traversed edge统计 */
            edgeCounter.incrementAndGet()

            nfa.transitions.get(q).foreach{ ts =>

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

        // ==========================
        // ✅ GraphX 对齐：vertex-level message
        // ==========================
        
        val grouped =
          buffer.groupBy { case ((dst,_),_) => dst }
        
        grouped.foreach{
        
          case (dst, entries) =>
        
            val targetWorker =
              partitionManager.workerOf(dst)
        
            // 通信统计（按 vertex 计数）
            if(targetWorker == id)
              DistributedMetrics.recordLocal()
            else{
              DistributedMetrics.recordRemote()
              NetworkSimulator.delay()
              simulateSerialization()
            }
        
            // 逐 state 发送（但只计 1 次 message）
            entries.foreach{
              case ((_,ns),nd) =>
        
                val message =
                  AsyncMessage(dst,ns,nd)
        
                batcher.add(targetWorker,message)
            }
        
            // ✅ 关键：message 只算一次（对齐 GraphX）
            MessageCounter.increment()
            IterationMetrics.message()
        }



    }

  }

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
    !queue.isEmpty || batcher.hasPending

  def stop():Unit =
    running = false

}

object Worker {

  val edgeCounter =
    new AtomicLong(0)

}