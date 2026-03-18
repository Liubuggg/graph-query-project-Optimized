package optimization

import scala.collection.mutable.BitSet

object Pruning {

  /**
   * Remove states that already exist.
   * Only propagate new states.
   */
  def prune(
      newStates: BitSet,
      existing: BitSet
  ): BitSet = {

    val diff = newStates.clone()
    diff --= existing
    diff

  }

  /**
   * Fast check if new states exist
   */
  def hasNewStates(
      newStates: BitSet,
      existing: BitSet
  ): Boolean = {

    val diff = newStates.clone()
    diff --= existing
    diff.nonEmpty
  }

}
