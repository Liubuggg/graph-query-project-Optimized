package metrics

import model.VertexState
import scala.collection.mutable

object PathStatistics {

  private var totalPaths: Long = 0
  private var totalDepth: Long = 0
  private var maxDepth: Int = 0

  private val histogram =
    mutable.Map[Int,Long]()

  def reset(): Unit = {

    totalPaths = 0
    totalDepth = 0
    maxDepth = 0

    histogram.clear()

  }

  def record(vs: VertexState): Unit = {

    vs.states.foreach {

      case (_,depth) =>

        totalPaths += 1
        totalDepth += depth

        if(depth > maxDepth)
          maxDepth = depth

        val prev =
          histogram.getOrElse(depth,0L)

        histogram(depth) = prev + 1

    }

  }

  def print(): Unit = {

    val avg =
      if(totalPaths == 0) 0
      else totalDepth.toDouble / totalPaths

    println()
    println("===== Path Statistics =====")

    println("Path count: " + totalPaths)
    println("Longest path: " + maxDepth)
    println("Average path length: " + avg)

    println()
    println("===== Path Length Distribution =====")

    histogram.toSeq
      .sortBy(_._1)
      .foreach {

        case(depth,count) =>

          println(
            s"depth $depth : $count"
          )

      }

  }

}