package engine.async

class GraphPartition(numWorkers: Int) {

  def getWorker(v: Long): Int = {
    (v % numWorkers).toInt
  }

}