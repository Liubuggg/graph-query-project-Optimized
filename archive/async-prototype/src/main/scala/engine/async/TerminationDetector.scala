package engine.async

class TerminationDetector(
    workers:Array[Worker]
){

  def active:Boolean = {

    workers.exists(_.hasWork)

  }

}