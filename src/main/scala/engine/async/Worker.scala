package engine.async

import scala.collection.mutable
import automaton.NFA
import optimization.StateControl

class Worker(
    val id: Int,
    nfa: NFA,
    partition: GraphPartition,
    router: MessageRouter
) {

  val queue =
    new WorkerQueue()

  /*
   * state table
   * (vertex,state) -> maxDepth
   */

  val stateTable =
    mutable.Map[(Long, Int), Int]()

  def enqueue(m: AsyncMessage): Unit = {
    queue.enqueue(m)
  }

  def process(
      adj: Map[Long, Map[String, Array[Long]]]
  ): Boolean = {

    var active = false

    while (queue.nonEmpty) {

      val m = queue.dequeue()

      val key = (m.vertex, m.state)

      val oldDepth =
        stateTable.getOrElse(key, -1)

      if (m.depth > oldDepth) {

        stateTable(key) = m.depth

        active = true

        if (StateControl.allow(m.depth)) {

          val edges =
            adj.getOrElse(m.vertex, Map())

          for ((label, targets) <- edges) {

            val nextStates =
              nfa.transitions
                .getOrElse(m.state, Seq())
                .filter(_.label == label)
                .map(_.next)

            for (q2 <- nextStates) {

              val closure =
                nfa.epsilonClosure(Set(q2))

              for (s2 <- closure) {

                for (v2 <- targets) {

                  val msg =
                    AsyncMessage(
                      v2,
                      s2,
                      m.depth + 1
                    )

                  val wid =
                    partition.getWorker(v2)

                  router.route(wid, msg)

                }

              }

            }

          }

        }

      }

    }

    active
  }

}