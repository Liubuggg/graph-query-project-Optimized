package query

sealed trait Regex

case class Label(value: String) extends Regex

case class Concat(left: Regex, right: Regex) extends Regex

case class Union(left: Regex, right: Regex) extends Regex

case class Star(expr: Regex) extends Regex

case class Plus(expr: Regex) extends Regex

case class Optional(expr: Regex) extends Regex