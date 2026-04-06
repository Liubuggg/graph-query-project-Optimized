package engine.async

class PartitionManager(
    workers:Int
){

  def workerOf(v:Long):Int =
    (v % workers).toInt

}