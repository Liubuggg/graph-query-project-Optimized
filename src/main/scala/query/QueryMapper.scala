package query

object QueryMapper {

  def map(q: String): String = {

    q match {

      case "Q1" => "b+"
      case "Q2" => "(b|d)+"
      case "Q3" => "(b|a)*b"
      case "Q4" => "b*b"
      case "Q5" => "(be)+"
      case "Q6" => "b+d"
      case "Q7" => "(b|e)+b"
      case "Q8" => "(be|b|ba)+"

      case other => other

    }

  }

}