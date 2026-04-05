package engine.async

class Coordinator(
  workers:Array[Worker],
  router:MessageRouter
){

  def run(
    adj:Map[Long,Map[String,Array[Long]]]
  ):Unit={

    var active=true

    while(active){

      workers.foreach(_.process(adj))

      active = router.route()

    }

  }

}