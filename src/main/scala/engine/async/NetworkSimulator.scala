package engine.async

object NetworkSimulator {

  def delay():Unit = {

    val ns =
      AsyncConfig.NETWORK_DELAY_NS

    if(ns > 0){

      val ms = ns / 1000000
      val nano = (ns % 1000000).toInt

      Thread.sleep(ms,nano)

    }

  }

}