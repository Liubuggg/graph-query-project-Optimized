package query

/**
 * 按数据集选择预定义查询。
 *
 * Q1、Q2 等只是某个数据集内部的查询编号，不能脱离数据集单独解释。
 * 如果传入的不是 Q<number>，则把它当作原始正则表达式原样返回。
 */
object QueryMapper {

  private val queriesByDataset: Map[String, Map[String, String]] = Map(
    "lubm" -> Map(
      "Q1" -> "((b|e)+(a|d))+",
      "Q2" -> "(b|e)+",
      "Q3" -> "(b|e)*(a|d)",
      "Q4" -> "(b(e|b))+",
      "Q5" -> "((b|e)+d)+",
      "Q6" -> "(b|e)*(a|d)+",
      "Q7" -> "(be|bd|ba)+",
      "Q8" -> "(b|e|a|d)+c"
    ),
    "livejournal" -> Map(
      "Q1" -> "b+",
      "Q2" -> "(b|c)+",
      "Q3" -> "(b|c)*(a)",
      "Q4" -> "(b(c|b))+",
      "Q5" -> "((b|c)+a)+",
      "Q6" -> "(b|c)*(a)+",
      "Q7" -> "(bc|ba|ca)+",
      "Q8" -> "(b|c|a)+c"
    ),
    "patents" -> Map(
      "Q1" -> "(c)+",
      "Q2" -> "(c)(c)(c)+",
      "Q3" -> "(c)*",
      "Q4" -> "((c)+c)+",
      "Q5" -> "(c)+c(c)+",
      "Q6" -> "((c)+)+",
      "Q7" -> "(c(c)+)+",
      "Q8" -> "(c)+c(c)+c+"
    )
  )

  def map(datasetPath: String, query: String): String = {
    val normalizedQuery = query.trim

    if (!normalizedQuery.matches("(?i)Q\\d+")) {
      normalizedQuery
    } else {
      val queryId = normalizedQuery.toUpperCase
      val dataset = detectDataset(datasetPath).getOrElse {
        throw new IllegalArgumentException(
          s"无法从数据集路径识别 Q 编号所属的数据集：$datasetPath。" +
            "请使用包含 lubm、livejournal 或 patents 的文件名，" +
            "或者直接传入正则表达式。"
        )
      }

      queriesByDataset(dataset).getOrElse(
        queryId,
        throw new IllegalArgumentException(
          s"数据集 $dataset 没有定义查询 $queryId；当前只定义 Q1 到 Q8。"
        )
      )
    }
  }

  private def detectDataset(datasetPath: String): Option[String] = {
    val fileName = datasetPath
      .replace('\\', '/')
      .split('/')
      .lastOption
      .getOrElse(datasetPath)
      .toLowerCase

    if (fileName.contains("lubm")) Some("lubm")
    else if (fileName.contains("livejournal")) Some("livejournal")
    else if (fileName.contains("patent")) Some("patents")
    else None
  }
}
