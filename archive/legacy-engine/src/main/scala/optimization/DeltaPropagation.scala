package optimization

import scala.collection.mutable

object DeltaPropagation {

  def deltaDepthAllowDeeper(
      newState: mutable.Map[Int,Int],
      oldState: mutable.Map[Int,Int]
  ): mutable.Map[Int,Int] = {

    val delta =
      mutable.Map[Int,Int]()

    newState.foreach{

      case (k,v) =>

        val prev =
          oldState.getOrElse(k,-1)

        // 允许更深路径传播
        if(prev == -1 || v != prev)
          delta(k) = v

    }

    delta

  }

}