package gpu

import org.apache.spark.sql.{DataFrame, SparkSession}
import org.apache.spark.sql.functions._
import org.apache.spark.sql.types.LongType
import org.apache.spark.storage.StorageLevel

/**
 * 面向 Spark SQL / NVIDIA GPU 插件的数据加载器。
 *
 * 这里刻意不用 Dataset.map 和 Scala 字符串拆分闭包，因为这些 JVM 闭包
 * 无法由 GPU 插件执行。所有清洗和类型转换均使用 Spark SQL 表达式。
 */
object GpuGraphLoader {

  def loadEdges(
      spark: SparkSession,
      path: String,
      mode: String
  ): DataFrame = {

    val normalized = spark.read
      .text(path)
      .select(trim(col("value")).as("line"))
      .filter(length(col("line")) > 0 && !col("line").startsWith("#"))
      .select(split(regexp_replace(col("line"), "\\s+", " "), " ").as("parts"))
      .filter(size(col("parts")) >= 2)

    val endpoints = normalized.select(
      element_at(col("parts"), 1).cast(LongType).as("src"),
      element_at(col("parts"), 2).cast(LongType).as("dst"),
      when(size(col("parts")) >= 3, element_at(col("parts"), 3))
        .otherwise(lit(null))
        .as("inputLabel")
    )

    val label = mode.toLowerCase match {
      case "labeled" => col("inputLabel")

      // 与原 GraphLoader 完全相同的无标签图伪标签规则。
      case "unlabeled" =>
        when(pmod(col("src") + col("dst"), lit(5)) === 0, lit("a"))
          .when(pmod(col("src") + col("dst"), lit(5)) === 1, lit("b"))
          .when(pmod(col("src") + col("dst"), lit(5)) === 2, lit("b"))
          .when(pmod(col("src") + col("dst"), lit(5)) === 3, lit("d"))
          .otherwise(lit("e"))

      case other =>
        throw new IllegalArgumentException(
          s"mode 必须是 labeled 或 unlabeled，收到：$other"
        )
    }

    endpoints
      .select(col("src"), col("dst"), label.as("label"))
      .filter(col("src").isNotNull && col("dst").isNotNull && col("label").isNotNull)
      .persist(StorageLevel.MEMORY_AND_DISK)
  }

  def buildVertices(edges: DataFrame): DataFrame =
    edges
      .select(col("src").as("v"))
      .union(edges.select(col("dst").as("v")))
      .distinct()
      .persist(StorageLevel.MEMORY_AND_DISK)
}
