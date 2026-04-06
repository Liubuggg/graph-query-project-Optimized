package engine.async

import java.util.concurrent.atomic.AtomicLong

object  EpochManager{

  private val counter =
    new AtomicLong(0)

  def tick():Unit = {

    val c =
      counter.incrementAndGet()

    if(c % AsyncConfig.EPOCH_INTERVAL == 0){

      Thread.sleep(1)

    }

  }

}