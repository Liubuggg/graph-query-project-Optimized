package utils

import org.apache.spark.util.LongAccumulator
import org.apache.spark.SparkContext

object Metrics {

  var messageCount: LongAccumulator = _
  var iterationCount: LongAccumulator = _

  def init(sc: SparkContext): Unit = {

    messageCount =
      sc.longAccumulator("messageCount")

    iterationCount =
      sc.longAccumulator("iterationCount")

  }

}