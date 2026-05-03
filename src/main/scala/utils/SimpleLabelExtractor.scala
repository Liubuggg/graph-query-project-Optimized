package utils

object SimpleLabelExtractor {

  /**
   * 从正则表达式中提取所有 label
   * 例如: ((b|e)+(a|d))+ -> Set(b,e,a,d)
   */
  def extractLabels(regex: String): Set[String] = {
    regex
      .filter(_.isLetter)
      .map(_.toString)
      .toSet
  }

}