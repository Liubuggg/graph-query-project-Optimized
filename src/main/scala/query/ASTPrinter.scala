package query

object ASTPrinter {

  def print(node: Regex, indent: String = ""): Unit = {

    node match {

      case Label(v) =>
        println(indent + "Label(" + v + ")")

      case Concat(l, r) =>
        println(indent + "Concat")
        print(l, indent + "  ")
        print(r, indent + "  ")

      case Union(l, r) =>
        println(indent + "Union")
        print(l, indent + "  ")
        print(r, indent + "  ")

      case Star(e) =>
        println(indent + "Star")
        print(e, indent + "  ")

      case Plus(e) =>
        println(indent + "Plus")
        print(e, indent + "  ")

      case Optional(e) =>
        println(indent + "Optional")
        print(e, indent + "  ")

    }

  }

}