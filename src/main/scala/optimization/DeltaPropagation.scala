package optimization

import scala.collection.mutable.BitSet

object DeltaPropagation {

  /**
   * Only propagate new states
   */
  def delta(
      newStates: BitSet,
      oldStates: BitSet
  ): BitSet = {

    val diff = newStates.clone()
    diff --= oldStates
    diff

  }

}