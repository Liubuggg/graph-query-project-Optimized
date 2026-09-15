package utils

import java.util.concurrent.atomic.AtomicLong

object MessageCounter {

  private val counter = new AtomicLong(0)

  def increment(): Unit = {
    counter.incrementAndGet()
  }

  def add(n: Long): Unit = {
    counter.addAndGet(n)
  }

  def get(): Long = {
    counter.get()
  }

  def reset(): Unit = {
    counter.set(0)
  }

}