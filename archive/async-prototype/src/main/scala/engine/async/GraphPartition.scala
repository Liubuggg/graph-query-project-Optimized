package engine.async

import scala.collection.mutable

class GraphPartition(
    adjacency: Map[Long,List[(String,Long)]],
    workers: Int
) {

  val localEdges =
    mutable.Map[Int, mutable.Map[Long,List[(String,Long)]]]()

  adjacency.foreach { case (v,edges) =>

    val w =
      workerOf(v)

    val map =
      localEdges.getOrElseUpdate(
        w,
        mutable.Map()
      )

    map(v) = edges

  }

  def workerOf(v:Long):Int =
    (v % workers).toInt

}