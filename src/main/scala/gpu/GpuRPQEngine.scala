package gpu

import automaton.NFA
import org.apache.spark.sql.{DataFrame, SparkSession}
import org.apache.spark.sql.functions._
import org.apache.spark.storage.StorageLevel

case class GpuIterationMetric(
    iteration: Int,
    messages: Long,
    activeVertices: Long,
    maxDepth: Int
)

case class GpuRPQResult(
    states: DataFrame,
    iterations: Seq[GpuIterationMetric],
    executionTimeMs: Long,
    converged: Boolean
)

/**
 * 使用 DataFrame 表示标准 all-pairs RPQ 的乘积图传播过程。
 *
 * DataFrame 在 CPU 对照运行和 GPU 运行中完全相同；是否使用 GPU 由
 * spark-submit 是否加载 NVIDIA Spark SQL 插件决定。这样可以把算法改写
 * 误差与硬件执行差异分开验证。
 *
 * 状态列为 (source, v, state, depth)：source 是路径起点，v 是当前顶点，
 * state 是 NFA 状态，depth 是首次到达该乘积图状态的最短边数。
 */
object GpuRPQEngine {

  def run(
      spark: SparkSession,
      edges: DataFrame,
      vertices: DataFrame,
      nfa: NFA,
      maxIterations: Int,
      config: GpuEngineConfig
  ): GpuRPQResult = {

    import spark.implicits._

    val transitionRows = nfa.transitions.toSeq.flatMap {
      case (sourceState, transitions) =>
        transitions
          .filterNot(_.label == "ε")
          .map(t => (sourceState, t.label, t.next))
    }

    val transitions = broadcast(
      transitionRows.toDF("srcState", "transitionLabel", "dstState")
    )

    val allStates =
      nfa.transitions.keys.toSet ++
        nfa.transitions.values.flatten.map(_.next).toSet +
        nfa.startState

    val closureRows = allStates.toSeq.flatMap { state =>
      nfa.epsilonClosure(Set(state)).toSeq.map(closureState => (state, closureState))
    }

    val closures = broadcast(
      closureRows.toDF("rawState", "closureState")
    )

    val initialStates = nfa
      .epsilonClosure(Set(nfa.startState))
      .toSeq
      .map(state => (state, 0))
      .toDF("state", "depth")

    var frontier = vertices
      .select(col("v").as("source"), col("v"))
      .crossJoin(broadcast(initialStates))
      .select(col("source"), col("v"), col("state"), col("depth"))
      .persist(StorageLevel.MEMORY_AND_DISK)

    // 先物化初始状态，避免其计算混入第一轮传播时间。
    frontier.count()

    var states = frontier
    var metrics = Vector.empty[GpuIterationMetric]
    var iteration = 0
    var finished = false

    val executionStart = System.nanoTime()

    while (iteration < maxIterations && !finished) {
      val propagationInput = if (config.propagateFrontierOnly) frontier else states

      val next = propagationInput.as("frontier")
        .join(
          edges.as("edge"),
          col("frontier.v") === col("edge.src")
        )
        .join(
          transitions.as("transition"),
          col("frontier.state") === col("transition.srcState") &&
            col("edge.label") === col("transition.transitionLabel")
        )
        .select(
          col("frontier.source").as("source"),
          col("edge.dst").as("v"),
          col("transition.dstState").as("rawState"),
          (col("frontier.depth") + 1).as("depth")
        )
        .join(closures.as("closure"), Seq("rawState"))
        .select(
          col("source"),
          col("v"),
          col("closure.closureState").as("state"),
          col("depth")
        )
        .groupBy("source", "v", "state")
        .agg(min("depth").as("depth"))
        .persist(StorageLevel.MEMORY_AND_DISK)

      /*
       * 标准 RPQ 是乘积图上的可达性问题。同一个 (source, v, state)
       * 只需访问一次；如果因为更长路径反复更新，带环图将无法自然收敛。
       * 同步逐层传播保证首次插入的 depth 是最短见证路径长度。
       */
      val updates = next
        .join(
          states.select("source", "v", "state"),
          Seq("source", "v", "state"),
          "left_anti"
        )
        .select("source", "v", "state", "depth")
        .persist(StorageLevel.MEMORY_AND_DISK)

      val messageCount = updates.count()

      if (messageCount == 0) {
        metrics :+= GpuIterationMetric(iteration + 1, 0L, 0L, 0)
        updates.unpersist()
        next.unpersist()
        finished = true
      } else {
        val activeVertices = updates.select("v").distinct().count()
        val iterationMaxDepth = updates
          .agg(max("depth").as("maxDepth"))
          .first()
          .getAs[Int]("maxDepth")

        metrics :+= GpuIterationMetric(
          iteration = iteration + 1,
          messages = messageCount,
          activeVertices = activeVertices,
          maxDepth = iterationMaxDepth
        )

        val previousStates = states
        val previousFrontier = frontier

        val mergedStates = states
          .union(updates)
          .groupBy("source", "v", "state")
          .agg(min("depth").as("depth"))
          .persist(StorageLevel.MEMORY_AND_DISK)

        // 物化后再释放旧表，防止 Spark 重新计算整条历史 lineage。
        mergedStates.count()
        states = mergedStates
        frontier = updates

        if (!(previousStates eq previousFrontier)) {
          previousStates.unpersist()
        }
        previousFrontier.unpersist()
        next.unpersist()

        iteration += 1
      }
    }

    // states 已物化；此时间统计核心迭代，不包含图文件首次读取。
    val executionTimeMs = (System.nanoTime() - executionStart) / 1000000L

    GpuRPQResult(
      states = states,
      iterations = metrics,
      executionTimeMs = executionTimeMs,
      converged = finished
    )
  }
}
