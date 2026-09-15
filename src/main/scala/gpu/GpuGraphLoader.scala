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

    require(
      mode.equalsIgnoreCase("labeled"),
      s"当前项目只接受 labeled 三列图数据，收到 mode=$mode"
    )

    val normalized = spark.read
      .text(path)
      .select(trim(col("value")).as("line"))
      .filter(length(col("line")) > 0 && !col("line").startsWith("#"))
      .select(split(regexp_replace(col("line"), "\\s+", " "), " ").as("parts"))

    val endpoints = normalized.select(
      element_at(col("parts"), 1).cast(LongType).as("src"),
      element_at(col("parts"), 2).cast(LongType).as("dst"),
      when(size(col("parts")) >= 3, element_at(col("parts"), 3))
        .otherwise(lit(null))
        .as("inputLabel")
    )

    // 不再在查询引擎内部合成伪标签；无标签数据应由独立预处理流程转换。
    val invalidRows = endpoints
      .filter(
        col("src").isNull ||
          col("dst").isNull ||
          col("inputLabel").isNull ||
          length(trim(col("inputLabel"))) === 0
      )
      .limit(1)
      .count()

    if (invalidRows > 0) {
      throw new IllegalArgumentException(
        s"数据集 $path 不是合法的 labeled 三列图；每行必须是 src dst label。"
      )
    }

    endpoints
      .select(col("src"), col("dst"), trim(col("inputLabel")).as("label"))
      .persist(StorageLevel.MEMORY_AND_DISK)
  }

  def buildVertices(edges: DataFrame): DataFrame =
    edges
      .select(col("src").as("v"))
      .union(edges.select(col("dst").as("v")))
      .distinct()
      .persist(StorageLevel.MEMORY_AND_DISK)
}
