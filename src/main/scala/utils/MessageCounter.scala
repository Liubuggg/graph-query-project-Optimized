package utils

/**
 * 消息计数器
 * 用于统计分布式执行过程中发送的消息数量
 */
object MessageCounter {

  // 当前消息数量
  private var count: Long = 0

  /**
   * 重置计数
   */
  def reset(): Unit = {
    count = 0
  }

  /**
   * 增加消息数量
   */
  def add(n: Long): Unit = {
    count += n
  }

  /**
   * 获取当前消息数量
   */
  def get(): Long = {
    count
  }

}