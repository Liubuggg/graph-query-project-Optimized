package gpu

/**
 * GPU 迁移阶段的执行配置。
 *
 * 第一阶段只实现 optimized DataFrame 模式；其他同步策略由 main.Main
 * 通过 GraphX 在 CPU 上运行。
 */
case class GpuEngineConfig(
    engineName: String,
    propagateFrontierOnly: Boolean
)

object GpuEngineConfig {

  def fromName(name: String): GpuEngineConfig =
    name.toLowerCase match {
      case "optimized" | "dfi" | "dfi-rpq" =>
        GpuEngineConfig(
          engineName = "optimized",
          propagateFrontierOnly = true
        )

      case other =>
        throw new IllegalArgumentException(
          s"GPU 基础版暂只支持 optimized/dfi/dfi-rpq，收到：$other。" +
            "其他引擎仍可通过 main.Main 在 CPU 上运行。"
        )
    }
}
