package query

/**
 * 项目使用的单字符标签正则表达式解析器。
 *
 * 优先级从高到低为：一元运算 (* + ?)、连接、并集 (|)。
 * 当前图数据使用 a、b、c 等单字符标签，因此连续字符表示连接，例如 ab。
 */
class QueryParser(input: String) {

  private val chars = input.replaceAll("\\s+", "")
  private var pos = 0

  private def atEnd: Boolean = pos >= chars.length

  private def peek: Char =
    if (atEnd) '\u0000' else chars(pos)

  private def consume(): Char = {
    if (atEnd) fail("表达式意外结束")
    val c = chars(pos)
    pos += 1
    c
  }

  private def fail(message: String): Nothing =
    throw new IllegalArgumentException(
      s"非法 RPQ 表达式 '$input'：$message（位置 $pos）"
    )

  private def isLabel(c: Char): Boolean =
    c.isLetterOrDigit || c == '_'

  def parse(): Regex = {
    if (chars.isEmpty) fail("表达式不能为空")

    val result = parseUnion()
    if (!atEnd) fail(s"无法识别的字符 '${peek}'")
    result
  }

  /** union: a|b */
  private def parseUnion(): Regex = {
    var left = parseConcat()

    while (peek == '|') {
      consume()
      if (atEnd || peek == ')' || peek == '|') {
        fail("并集运算符 | 后缺少表达式")
      }
      left = Union(left, parseConcat())
    }

    left
  }

  /** concat: ab；连接不写显式运算符。 */
  private def parseConcat(): Regex = {
    var left = parseUnary()

    while (isLabel(peek) || peek == '(') {
      left = Concat(left, parseUnary())
    }

    left
  }

  /** 每个基本表达式最多跟一个一元运算符。 */
  private def parseUnary(): Regex = {
    val base = parseBase()

    peek match {
      case '*' =>
        consume()
        Star(base)
      case '+' =>
        consume()
        Plus(base)
      case '?' =>
        consume()
        Optional(base)
      case _ => base
    }
  }

  /** label or (expr) */
  private def parseBase(): Regex = {
    if (peek == '(') {
      consume()
      if (peek == ')') fail("括号内不能为空")

      val expr = parseUnion()
      if (peek != ')') fail("缺少右括号 )")
      consume()
      expr
    } else if (isLabel(peek)) {
      Label(consume().toString)
    } else if (atEnd) {
      fail("表达式意外结束")
    } else {
      fail(s"此处不能出现字符 '${peek}'")
    }
  }
}

object QueryParser {
  def parse(query: String): Regex =
    new QueryParser(query).parse()
}
