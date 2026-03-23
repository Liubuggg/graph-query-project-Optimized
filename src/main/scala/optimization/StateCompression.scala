package optimization

import scala.collection.mutable

object StateCompression {

  /**
   * Merge two state maps
   * Keep minimal depth
   */
  def mergeDepth(
      a: mutable.Map[Int,Int],
      b: mutable.Map[Int,Int]
  ): mutable.Map[Int,Int] = {

    val result = a.clone()

    b.foreach{ case (state,depth) =>

      if(!result.contains(state) || result(state) > depth){
        result(state) = depth
      }

    }

    result
  }

}