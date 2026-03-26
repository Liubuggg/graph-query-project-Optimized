package optimization

import scala.collection.mutable

object StateCompression {

  /**
   * Merge states
   * Keep MAX depth instead of MIN depth
   */
  def mergeDepth(
      a: mutable.Map[Int,Int],
      b: mutable.Map[Int,Int]
  ): mutable.Map[Int,Int] = {

    val result = a.clone()

    b.foreach{ case (state,depth) =>

      val prev =
        result.getOrElse(state,-1)

      // 改成保留更深路径
      if(depth > prev){
        result(state) = depth
      }

    }

    result
  }

}