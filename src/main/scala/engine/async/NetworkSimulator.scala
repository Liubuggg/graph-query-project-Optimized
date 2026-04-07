package engine.async

object NetworkSimulator {

  def delay():Unit = {

    val ns = AsyncConfig.NETWORK_DELAY_NS

    if(ns <= 0) return

    val start = System.nanoTime()
    val end = start + ns

    // busy wait 精确模拟纳秒延迟
    while(System.nanoTime() < end){
      // spin
    }

  }

}