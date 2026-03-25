package query

object QueryMapper {

  def map(q: String): String = {

    q match {

      //case "Q1" => "((b|e)+(a|d))+"
      //case "Q2" => "(b|e)+"
      //case "Q3" => "(b|e)*(a|d)"
      //case "Q4" => "(b(e|b))+"
      //case "Q5" => "((b|e)+d)+"
      //case "Q6" => "(b|e)*(a|d)+"
      //case "Q7" => "(be|bd|ba)+"
      //case "Q8" => "(b|e|a|d)+c"

      case "Q1" => "(b|c)+"
      case "Q2" => "((b|c)+(a))+"
      case "Q3" => "(b|c)*(a)"
      case "Q4" => "(b(c|b))+"
      case "Q5" => "((b|c)+a)+"
      case "Q6" => "(b|c)*(a)+"
      case "Q7" => "(bc|ba|ca)+"
      case "Q8" => "(b|c|a)+c"

      case other => other

    }

  }

}

