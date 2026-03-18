package optimization

import scala.collection.mutable.BitSet

object MessageOptimizer {

  /**
   * Decide whether message should be sent
   */
  def shouldSend(states: BitSet): Boolean = {

    states.nonEmpty

  }

  /**
   * Check if sending states will change receiver
   */
  def shouldPropagate(
      newStates: Set[Int],
      existing: Set[Int]
  ): Boolean = {

    val diff = newStates -- existing
    diff.nonEmpty

  }

}