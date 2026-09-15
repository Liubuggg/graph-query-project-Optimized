package optimization

import scala.collection.mutable

object Pruning {

  def pruneDepth(
      next: mutable.Map[Int,Int],
      old: mutable.Map[Int,Int]
  ): mutable.Map[Int,Int] = {

    val result =
      mutable.Map[Int,Int]()

    next.foreach{

      case(state,depth)=>

        val prev =
          old.getOrElse(state,-1)

        // 只有更深才传播
        if(depth > prev){
          result(state)=depth
        }

    }

    result

  }

}