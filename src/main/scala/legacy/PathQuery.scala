package legacy
import org.apache.spark._
import org.apache.spark.graphx._
import org.apache.spark.rdd.RDD
import org.apache.spark.util.LongAccumulator

object PathQuery {

  // ==============================
  // 查询自动机结构
  // ==============================

  case class Query(
      transitions: Map[(Int, String), Set[Int]], // 状态转移函数
      start: Int,                                // 初始状态
      accept: Set[Int]                           // 接受状态集合
  )

  // ==============================
  // 构造查询自动机
  // ==============================

  def buildQuery(name: String): Query = {

    name match {

      // Q1: 单跳 c
      case "Q1" =>
        Query(
          Map((0,"c") -> Set(1)),
          0,
          Set(1)
        )

      // Q2: c c
      case "Q2" =>
        Query(
          Map(
            (0,"c")->Set(1),
            (1,"c")->Set(2)
          ),
          0,
          Set(2)
        )

      // Q3: c b
      case "Q3" =>
        Query(
          Map(
            (0,"c")->Set(1),
            (1,"b")->Set(2)
          ),
          0,
          Set(2)
        )

      // Q4: c*
      case "Q4" =>
        Query(
          Map(
            (0,"c")->Set(0)
          ),
          0,
          Set(0)
        )

      // Q5: c | b
      case "Q5" =>
        Query(
          Map(
            (0,"c")->Set(1),
            (0,"b")->Set(1)
          ),
          0,
          Set(1)
        )
    }
  }

  // ==============================
  // 为无标签图生成伪标签
  // ==============================

  def pseudoLabel(src: Long, dst: Long): String = {

    val v = ((src + dst) % 3).toInt

    if (v == 0) "a"
    else if (v == 1) "b"
    else "c"
  }

  // ==============================
  // 主程序
  // ==============================

  def main(args: Array[String]) {

    val dataset = args(0)
    val mode = args(1)
    val queryName = args(2)

    val conf = new SparkConf().setAppName("GraphX-RPQ-Baseline")
    val sc = new SparkContext(conf)

    println("===================================")
    println(s"Dataset: $dataset")
    println(s"Mode: $mode")
    println(s"Query: $queryName")
    println("===================================")

    val query = buildQuery(queryName)

    // ==============================
    // 读取图边
    // ==============================

    val edges: RDD[Edge[String]] =
      sc.textFile(dataset)
        .filter(_.trim.nonEmpty)
        .filter(!_.startsWith("#"))
        .map { line =>

          val parts = line.split("\\s+")

          val src = parts(0).toLong
          val dst = parts(1).toLong

          val label =
            if (mode == "labeled")
              parts(2)
            else
              pseudoLabel(src,dst)

          Edge(src,dst,label)
        }

    // ==============================
    // 构造顶点状态
    // 每个顶点初始状态 = start state
    // ==============================

    val vertices: RDD[(VertexId, Set[Int])] =
      edges.flatMap(e => Iterator(e.srcId,e.dstId))
           .distinct()
           .map(id => (id,Set(query.start)))

    val graph = Graph(vertices,edges)

    // ==============================
    // Pregel 迭代计数器
    // ==============================

    val iterationCounter: LongAccumulator =
      sc.longAccumulator("PregelIterations")

    val startTime = System.currentTimeMillis()

    // ==============================
    // Pregel 执行
    // ==============================

    val result = graph.pregel(Set[Int](),20)(

      // 顶点程序：更新状态
      (id,state,msg) => {

        // 如果有新状态到达
        if (msg.nonEmpty) {
          iterationCounter.add(1)
        }

        state ++ msg
      },

      // 边传播逻辑
      triplet => {

        val label = triplet.attr

        val msgs =
          for {
            s <- triplet.srcAttr
            if query.transitions.contains((s,label))
            next <- query.transitions((s,label))
            if !triplet.dstAttr.contains(next)
          } yield (triplet.dstId,Set(next))

        msgs.iterator
      },

      // 消息合并
      (a,b)=>a++b
    )

    // ==============================
    // 查询匹配结果
    // ==============================

    val matches =
      result.vertices.filter{
        case (_,states)=>states.exists(query.accept.contains)
      }

    val count = matches.count()

    val endTime = System.currentTimeMillis()

    // ==============================
    // 输出统计信息
    // ==============================

    val vertexCount = graph.vertices.count()
    val edgeCount = graph.edges.count()

    val activeVertices =
      result.vertices.filter(_._2.nonEmpty).count()

    println(s"Vertices: $vertexCount")
    println(s"Edges: $edgeCount")

    println(s"Match vertices: $count")

    println(s"Active vertices: $activeVertices")

    println(s"Pregel message updates: ${iterationCounter.value}")

    println(s"Execution Time(ms): ${endTime-startTime}")

    println("Sample Results:")

    matches.take(5).foreach(println)

    sc.stop()
  }
}