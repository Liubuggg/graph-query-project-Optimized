package optimization

import scala.collection.mutable.BitSet

object StateCompression {

  def compress(states: Set[Int]): BitSet = {
    val bs = BitSet()
    states.foreach(bs.add)
    bs
  }

  def merge(a: BitSet, b: BitSet): BitSet = {
    val r = a.clone()
    r ++= b
    r
  }

  def contains(a: BitSet, state: Int): Boolean = {
    a.contains(state)
  }

}