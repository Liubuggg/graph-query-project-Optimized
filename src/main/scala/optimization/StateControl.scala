package optimization

object StateControl {

  /** 最大路径深度限制 */
  val MAX_DEPTH = 30

  def allow(depth: Int): Boolean = {

    depth <= MAX_DEPTH

  }

}