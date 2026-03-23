package optimization

object DeltaPropagation {

  def deltaDepth(
      oldMap: scala.collection.mutable.Map[Int,Int],
      newMap: scala.collection.mutable.Map[Int,Int]
  ): scala.collection.mutable.Map[Int,Int] = {

    val result =
      scala.collection.mutable.Map[Int,Int]()

    oldMap.foreach { case (k,v) =>
      result(k) = v
    }

    newMap.foreach { case (k,v) =>

      val prev =
        result.getOrElse(k, Int.MaxValue)

      if (v < prev) {
        result(k) = v
      }

    }

    result
  }

}