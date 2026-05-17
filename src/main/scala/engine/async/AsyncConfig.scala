package engine.async

object AsyncConfig {

  // worker线程数
  var NUM_WORKERS = 4

  // partition数量
  var NUM_PARTITIONS = 4

  // message batch size
  var BATCH_SIZE = 64

  // 模拟网络延迟(ns)
  var NETWORK_DELAY_NS = 14000

  // epoch barrier
  var EPOCH_INTERVAL = 2000

}