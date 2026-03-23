package optimization

import scala.collection.mutable

object Pruning {

  /**
   * Remove states that are not better than existing
   */
  def pruneDepth(
      newStates: mutable.Map[Int,Int],
      existing: mutable.Map[Int,Int]
  ): mutable.Map[Int,Int] = {

    val result = mutable.Map[Int,Int]()

    newStates.foreach{ case (s,d) =>

      if(!existing.contains(s) || existing(s) > d){
        result(s) = d
      }

    }

    result
  }

}
