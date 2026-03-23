package model

import scala.collection.mutable

case class VertexState(

  /** state -> minDepth */
  states: mutable.Map[Int, Int],

  /** frontier states (delta of this round) */
  frontier: mutable.Map[Int, Int]

)
