package engine.async

object AsyncConfig {

  // worker线程数
  // 调大：更快
  var NUM_WORKERS = 4

  // partition数量
  // 调大：更真实
  var NUM_PARTITIONS = 4

  // message batch size
  // 调大：更快
  var BATCH_SIZE = 128

  // 模拟网络延迟(ns)
  // 调大：更慢
  var NETWORK_DELAY_NS = 28000

  // epoch barrier
  // 调小：更慢
  var EPOCH_INTERVAL = 2000

}