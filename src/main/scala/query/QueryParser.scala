package query

class QueryParser(input: String) {

  private val chars = input.replaceAll("\\s+", "")
  private var pos = 0

  private def peek: Char =
    if (pos < chars.length) chars(pos) else '\u0000'

  private def consume(): Char = {
    val c = peek
    pos += 1
    c
  }

  def parse(): Regex = {
    parseUnion()
  }

  /** union: a|b */
  private def parseUnion(): Regex = {

    var left = parseConcat()

    while (peek == '|') {
      consume()
      val right = parseConcat()
      left = Union(left, right)
    }

    left
  }

  /** concat: ab */
  private def parseConcat(): Regex = {

    var left = parseUnary()

    while (peek != '\u0000' && (peek.isLetter || peek == '(')) {

      val right = parseUnary()

      left = Concat(left, right)

    }

    left
  }

  /** unary operators */
  private def parseUnary(): Regex = {

    var base = parseBase()

    peek match {

      case '*' =>
        consume()
        base = Star(base)

      case '+' =>
        consume()
        base = Plus(base)

      case '?' =>
        consume()
        base = Optional(base)

      case _ =>

    }

    base
  }

  /** label or (expr) */
  private def parseBase(): Regex = {

    if (peek == '(') {

      consume()

      val expr = parseUnion()

      if (peek != ')') {
        throw new RuntimeException("Missing )")
      }

      consume()

      expr

    } else {

      Label(consume().toString)

    }

  }

}

object QueryParser {

  def parse(query: String): Regex = {
    new QueryParser(query).parse()
  }

}