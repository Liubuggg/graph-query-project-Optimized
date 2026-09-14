package gpu

/**
 * GPU 迁移阶段的执行配置。
 *
 * 第一阶段只实现本科毕设最终组合策略对应的 optimized 模式。
 * 其他 GraphX 引擎继续由原来的 main.Main 运行，避免在迁移过程中
 * 同时改变算法语义和实验口径。
 */
case class GpuEngineConfig(
    engineName: String,
    propagateFrontierOnly: Boolean,
    useTransitionIndex: Boolean
)

object GpuEngineConfig {

  def fromName(name: String): GpuEngineConfig =
    name.toLowerCase match {
      case "optimized" | "dfi" | "dfi-rpq" =>
        GpuEngineConfig(
          engineName = "optimized",
          propagateFrontierOnly = true,
          useTransitionIndex = true
        )

      case other =>
        throw new IllegalArgumentException(
          s"GPU 基础版暂只支持 optimized/dfi/dfi-rpq，收到：$other。" +
            "其他引擎仍可通过 main.Main 在 CPU 上运行。"
        )
    }
}
