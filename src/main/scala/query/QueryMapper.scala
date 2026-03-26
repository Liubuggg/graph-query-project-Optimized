package query

object QueryMapper {

  def map(q: String): String = {

    q match {

      //lubm_graph.txt
      //case "Q1" => "((b|e)+(a|d))+"
      //case "Q2" => "(b|e)+"
      //case "Q3" => "(b|e)*(a|d)"
      //case "Q4" => "(b(e|b))+"
      //case "Q5" => "((b|e)+d)+"
      //case "Q6" => "(b|e)*(a|d)+"
      //case "Q7" => "(be|bd|ba)+"
      //case "Q8" => "(b|e|a|d)+c"

      //livejournal_graph.txt
      //case "Q1" => "(b|c)+"
      //case "Q2" => "((b|c)+(a))+"
      //case "Q3" => "(b|c)*(a)"
      //case "Q4" => "(b(c|b))+"
      //case "Q5" => "((b|c)+a)+"
      //case "Q6" => "(b|c)*(a)+"
      //case "Q7" => "(bc|ba|ca)+"
      //case "Q8" => "(b|c|a)+c"

      //patents_graph.txt
      case "Q1" => "(c)+"
      case "Q2" => "(c)(c)(c)+"
      case "Q3" => "(c)*"
      case "Q4" => "((c)+c)+"
      case "Q5" => "(c)+c(c)+"
      case "Q6" => "((c)+)+"
      case "Q7" => "(c(c)+)+"
      case "Q8" => "(c)+c(c)+c+"

      case other => other

    }

  }

}

