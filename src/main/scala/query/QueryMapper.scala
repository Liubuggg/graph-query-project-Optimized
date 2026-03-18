package query

object QueryMapper {

  def map(q: String): String = {

    q match {

      case "Q1" => "b+"
      case "Q2" => "(b|e)+"
      case "Q3" => "(b|e)*b"
      case "Q4" => "b*b"
      case "Q5" => "(ba)+"
      case "Q6" => "b+a"
      case "Q7" => "(b|e)+a"
      case "Q8" => "(ba|eb)+"

      case other => other

    }

  }

}