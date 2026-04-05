package engine.async

class Coordinator(
    workers: Array[Worker]
) {

  def run(
      adj: Map[Long, Map[String, Array[Long]]]
  ): Unit = {

    var active = true

    while (active) {

      active = false

      for (w <- workers) {

        val a =
          w.process(adj)

        if (a)
          active = true

      }

    }

  }

}