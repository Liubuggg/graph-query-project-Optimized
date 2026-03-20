package model

import scala.collection.mutable.BitSet

case class VertexState(

  /** all states reached so far */
  states: BitSet,

  /** states discovered in last iteration */
  frontier: BitSet

)