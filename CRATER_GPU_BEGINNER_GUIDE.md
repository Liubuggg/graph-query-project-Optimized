# 在 ACT Crater 平台运行 RPQ GPU 基础版：小白操作手册

更新时间：2026-09-08

## 0. 先说结论

当前代码已经具备一个可测试的 GPU 基础版：

- 入口类是 `main.GpuMain`；
- 图和状态传播使用 Spark DataFrame，而不是原来的 GraphX/RDD；
- 通过 NVIDIA RAPIDS Accelerator for Apache Spark，把受支持的 DataFrame/SQL 算子替换为 GPU 算子；
- 同一套 DataFrame 代码可以用 `cpu` 和 `gpu` 两种后端运行，方便核对结果。

本机已确认：

- 当前 64 个 Scala 源文件可以通过编译；
- assembly JAR 可以成功生成；
- JAR 中包含 `main.GpuMain` 和 `gpu.*` 类；
- `test.txt + c+` 能进入并完成传播，五轮消息数为 `8、6、4、2、0`。

尚未确认：

- Crater 上选用的镜像有没有 Java 17、Spark 3.5.1 和 RAPIDS 插件；
- CUDA、Spark 和 RAPIDS 的版本是否匹配；
- Spark 执行计划中的核心算子是否真的被换成 GPU 算子；
- GPU 版结果是否与 DataFrame CPU 版完全一致；
- GPU 版是否比 CPU 版快。

所以第一次上平台的目标不是“马上跑大图并证明加速”，而是按顺序完成：

1. 申请到一张 GPU；
2. 检查容器环境；
3. 上传并找到 JAR 和小测试图；
4. 先跑 DataFrame CPU 对照；
5. 再加载 RAPIDS 跑 GPU；
6. 用日志和 `nvidia-smi` 证明 GPU 确实参与；
7. 对比 CPU/GPU 结果；
8. 最后才逐步换大图。

---

## 1. 你需要准备的两个文件

第一次只上传以下两个文件，不要上传整个 4.8 GB 数据目录。

### 1.1 程序 JAR

Mac 上的路径：

```text
/Users/liujiaxuan/graph-query-project/target/scala-2.12/graphpathquery_2.12-0.1.jar
```

这是给集群 `spark-submit` 使用的瘦 JAR，当前大小约 287 KB，只包含项目代码。优先上传它，避免把本机 Spark 依赖和集群 Spark 重复打包。

同目录下约 242 MiB 的 `GraphPathQuery-assembly-0.1.jar` 是 fat JAR，暂时保留备用，但第一次不要上传它。

### 1.2 最小测试图

Mac 上的路径：

```text
/Users/liujiaxuan/graph-data/datasets/test.txt
```

内容是五条带标签 `c` 的边。第一次查询直接使用正则表达式 `c+`，不要使用 `Q1`，因为当前 `Q1` 到 `Q8` 的映射只对应 LiveJournal，换数据集会造成含义混乱。

---

## 2. 在 Crater 文件系统中创建目录并上传

### 2.1 进入文件系统

1. 保持 EasyConnect 已连接。
2. 打开 `https://gpu.act.buaa.edu.cn/`。
3. 左侧点击“数据与镜像”。
4. 点击“文件系统”。
5. 进入“用户空间”。不要上传到“公共空间”或“账户空间”。

### 2.2 创建目录

在用户空间依次创建：

```text
rpq-gpu
rpq-gpu/app
rpq-gpu/data
rpq-gpu/logs
rpq-gpu/rapids
```

目录作用：

- `app`：程序 JAR；
- `data`：测试图；
- `logs`：CPU、GPU 和显卡监控日志；
- `rapids`：以后存放与环境匹配的 RAPIDS 插件 JAR。

### 2.3 上传文件

1. 进入 `rpq-gpu/app`。
2. 点击左上角“上传文件”。
3. 选择 `graphpathquery_2.12-0.1.jar`。
4. 等待上传完成，不要在进度未结束时刷新页面。
5. 进入 `rpq-gpu/data`。
6. 上传 `test.txt`。

Crater 网页一次只能上传一个文件，单文件限制 1 GB。以后要上传多个小文件时先压缩；超过 1 GB 的文件不要硬传，应在 Jupyter 中传输或联系管理员。

---

## 3. 新建第一次 Jupyter GPU 作业

### 3.1 进入页面

1. 左侧点击“我的作业”。
2. 点击“交互式作业”。
3. 点击“新建 Jupyter Lab 作业”。

### 3.2 基本设置

第一次建议填写：

| 字段 | 建议值 | 原因 |
|---|---:|---|
| 作业名称 | `rpq-gpu-smoke` | 表示小图冒烟测试 |
| CPU | `8` 核 | 与现有运行参数一致 |
| 内存 | `32` GiB | 小图足够；首轮无需 64 GiB |
| GPU | `1` 卡 | 当前基础版只需单卡 |
| GPU 型号 | V100 或当前空闲且 RAPIDS 支持的卡 | 不要为了等特定型号长期占队列 |
| CPU 绑核 | 关闭 | 第一次调试不需要 |
| 目标节点控制 | 关闭 | 不要无故限定节点 |
| 状态通知 | 开启 | 便于知道排队、启动或失败 |

点击“空闲资源查询”先看卡是否空闲。如果某型号没有空闲卡，可以换一种受支持型号。Jupyter 作业排队超过 5 分钟仍没有资源时，平台会自动取消，这不是代码失败；减少 CPU/内存或换空闲 GPU 后重新提交即可。

### 3.3 容器镜像：最容易选错的一项

镜像必须同时满足：

1. Linux `amd64`；
2. 能看到分配的 NVIDIA GPU；
3. 有 Java，优先 Java 17；
4. 有 Spark 3.5.x，最好与项目的 3.5.1 相同；
5. 有与 CUDA、Spark、Scala 相匹配的 RAPIDS Accelerator JAR。

镜像选择器中的“公共”和人名分别表示可见性与镜像提交者，不代表你会进入对方正在运行的容器。每个作业都会从镜像模板创建独立容器；但是第三方公共镜像可能包含未知启动脚本、代理和软件版本，所以仍然要看来源、构建详情和 Dockerfile。

当前平台列表首先显示的镜像名称类似：

```text
VS Code Server with UV Python3.12, CUDA13 and Mihomo proxy in Ubuntu24
```

这个名称只证明镜像声称带 CUDA 13，不能证明带 Spark、Java 或 RAPIDS，而且带有 Mihomo proxy。考虑到实验室禁止在集群上运行无关代理/穿透工具，也考虑到此前代理与 ACT VPN 冲突，本项目不建议选它。

最省事的正确做法，是向师兄确认一句：

> Crater 上有没有已经配置好 Spark 3.5.x + Scala 2.12 + NVIDIA RAPIDS Accelerator 的镜像？镜像全名是什么？

如果有，优先选实验室现成且来源可信的镜像；如果没有，建议制作自己的私有镜像。Crater 支持“Python+CUDA”“基于现有镜像”“Dockerfile”“Envd”四种构建方式。由于本项目需要同时固定 Java、Spark 和 RAPIDS JAR，最终建议使用“基于 Dockerfile 构建”。

你可以先在临时容器里手工安装并验证命令，但默认情况下系统层改动会在作业停止后丢失。Crater 虽然支持把当前容器保存成镜像，但官方更推荐 Dockerfile 或低代码构建，因为大型镜像保存容易受到网络和镜像体积影响。适合本项目的顺序是：先在临时容器验证一次安装命令，再把成功命令写进 Dockerfile，构建可复现的私有镜像。

### 3.4 数据挂载

页面默认把用户空间挂载到：

```text
/home/liujx26
```

保留这个默认设置，不要删除，也不要随意改挂载点。上传成功后，容器里预计能看到：

```text
/home/liujx26/rpq-gpu/app/graphpathquery_2.12-0.1.jar
/home/liujx26/rpq-gpu/data/test.txt
/home/liujx26/rpq-gpu/logs
/home/liujx26/rpq-gpu/rapids
```

### 3.5 外部访问和环境变量

- 外部访问：不添加端口转发规则；Jupyter 自带入口已经够用。
- 环境变量：第一次先不填。
- 网络：若页面有网络开关，环境体检阶段不需要开启。只有确实需要下载依赖并且平台规则允许时才开启。

最后再次核对“1 张 GPU、32 GiB 内存、默认用户目录挂载”后提交。

---

## 4. 进入作业和 Terminal

1. 返回“交互式作业”。
2. 等状态从“等待/排队”变为“运行中”。
3. 点击作业名称进入详情。
4. 点击“Terminal”或进入 Jupyter Lab 后点击 `File -> New -> Terminal`。

如果排队 5 分钟后作业消失或显示取消，先查看“空闲资源”，换资源规格重新建，不要修改代码。

---

## 5. 第一阶段：只做环境体检

以下命令一次复制一行。每行执行后看完输出，再执行下一行。

### 5.1 确认当前位置和挂载目录

```bash
whoami
```

预期包含：

```text
liujx26
```

```bash
pwd
```

```bash
ls -lah /home/liujx26/rpq-gpu/app
```

```bash
ls -lah /home/liujx26/rpq-gpu/data
```

应当分别看到 JAR 和 `test.txt`。如果看不到，先解决挂载或上传位置，不要继续跑 Spark。

### 5.2 确认 GPU 真正分配给容器

```bash
echo "$CUDA_VISIBLE_DEVICES"
```

```bash
nvidia-smi
```

成功标准：`nvidia-smi` 显示显卡型号、驱动版本和显存信息。

常见异常：

- `nvidia-smi: command not found`：镜像没有工具，或镜像不合适；
- `No devices were found`：作业没有真正申请 GPU；
- `Failed to initialize NVML`：容器和驱动环境有问题；
- 显示 GPU 但利用率为 0%：这里只是检查环境，属于正常现象。

### 5.3 检查 Java

```bash
java -version
```

推荐 Java 17。Java 8/11 也可能能运行某些 Spark/RAPIDS 组合，但必须以所选镜像的兼容说明为准。不要使用 Java 21 作为第一次集群测试环境。

如果显示 `java: command not found`，当前镜像不适合直接运行本项目。

### 5.4 检查 Spark

```bash
command -v spark-submit
```

```bash
spark-submit --version
```

理想输出是 Spark 3.5.1、Scala 2.12。Spark 3.5.x 的其他补丁版本可能可用，但必须同时确认 RAPIDS 支持该版本。

如果显示 `spark-submit: command not found`，不要继续执行后面的 GPU 命令。换实验室的 Spark/RAPIDS 镜像，或者后续制作专用镜像。

### 5.5 查找 RAPIDS 插件

先在常见目录中找：

```bash
find /opt /usr/local /home/liujx26 -type f -name 'rapids-4-spark_2.12-*.jar' 2>/dev/null
```

如果找到了，复制完整路径，后面会赋给 `RAPIDS_PLUGIN_JAR`。

如果没有找到，不要随便下载任意版本。RAPIDS JAR 的 Scala、Spark 和 CUDA 分类必须与当前环境兼容，否则常见结果是类加载错误、CUDA 初始化错误或直接回退 CPU。

### 5.6 保存体检结果

把以下整段复制到 Terminal：

```bash
mkdir -p /home/liujx26/rpq-gpu/logs
{
  echo '===== DATE ====='
  date
  echo '===== HOST ====='
  hostname
  echo '===== GPU ====='
  nvidia-smi
  echo '===== JAVA ====='
  java -version
  echo '===== SPARK ====='
  spark-submit --version
  echo '===== RAPIDS JARS ====='
  find /opt /usr/local /home/liujx26 -type f -name 'rapids-4-spark_2.12-*.jar' 2>/dev/null
} 2>&1 | tee /home/liujx26/rpq-gpu/logs/environment.txt
```

如果这里的 Java、Spark 或 RAPIDS 任一项缺失，先停止在“环境准备”，不要把应用错误和环境错误混在一起。

---

## 6. 第二阶段：先跑同一套 DataFrame CPU 对照

即使申请了 GPU，也先用 `backend=cpu` 跑一次。这样验证的是容器里的 Spark、JAR、文件路径和代码逻辑，不涉及 RAPIDS。

### 6.1 设置三个路径

```bash
APP_JAR=/home/liujx26/rpq-gpu/app/graphpathquery_2.12-0.1.jar
```

```bash
DATASET=/home/liujx26/rpq-gpu/data/test.txt
```

```bash
LOG_DIR=/home/liujx26/rpq-gpu/logs
```

### 6.2 再确认文件存在

```bash
ls -lh "$APP_JAR" "$DATASET"
```

### 6.3 执行 CPU 对照

```bash
spark-submit \
  --class main.GpuMain \
  --master 'local[8]' \
  --driver-memory 20g \
  --conf spark.sql.shuffle.partitions=8 \
  --conf spark.ui.showConsoleProgress=false \
  "$APP_JAR" \
  "$DATASET" labeled optimized 'c+' 7 cpu \
  2>&1 | tee "$LOG_DIR/test-dataframe-cpu.log"
```

六个应用参数按顺序是：

```text
数据文件  数据模式  引擎  查询  最大迭代数  后端
```

本次含义：

- `test.txt`：最小图；
- `labeled`：每行是“源点 目标点 边标签”；
- `optimized`：当前优化配置；
- `c+`：一个或多个 `c`；
- `7`：最多传播 7 轮；
- `cpu`：DataFrame CPU 对照，不加载 GPU 插件。

成功时应看到：

```text
Backend       : cpu
RAPIDS enabled: false
```

并看到迭代指标。最小图目前的传播消息数应当是：

```text
1 8 4 1
2 6 3 2
3 4 2 3
4 2 1 4
5 0 0 0
```

注意：当前实现会触发较多 Spark action，小图也可能需要较长时间。GPU 初始化和调度开销对小图尤其明显，因此小图只用于判断正确性，不能用于证明加速。

---

## 7. 第三阶段：运行 GPU 版

只有以下四项全部通过才能继续：

- `nvidia-smi` 正常；
- `java -version` 正常；
- `spark-submit --version` 正常；
- 找到了兼容的 `rapids-4-spark_2.12-....jar`。新版 x86_64 CUDA 12 JAR 可能没有 `cuda12` 后缀，而 CUDA 13 JAR 使用 `cuda13` 分类，必须以 NVIDIA 下载页为准。

### 7.1 设置 RAPIDS JAR 路径

下面只是示例。必须替换成第 5.5 步找到的真实路径：

```bash
RAPIDS_PLUGIN_JAR=/真实路径/rapids-4-spark_2.12-版本.jar
```

确认文件存在：

```bash
ls -lh "$RAPIDS_PLUGIN_JAR"
```

### 7.2 打开第二个 Terminal 监控 GPU

在 Jupyter Launcher 再开一个 Terminal，执行：

```bash
nvidia-smi \
  --query-gpu=timestamp,index,name,utilization.gpu,memory.used,memory.total \
  --format=csv \
  --loop=1 \
  | tee /home/liujx26/rpq-gpu/logs/test-gpu-monitor.csv
```

让它保持运行。测试结束后在这个 Terminal 按 `Control + C` 停止监控。

### 7.3 在第一个 Terminal 运行 GPU 版

```bash
spark-submit \
  --class main.GpuMain \
  --master 'local[8]' \
  --driver-memory 20g \
  --jars "$RAPIDS_PLUGIN_JAR" \
  --conf spark.plugins=com.nvidia.spark.SQLPlugin \
  --conf spark.rapids.sql.enabled=true \
  --conf spark.kryo.registrator=com.nvidia.spark.rapids.GpuKryoRegistrator \
  --conf spark.rapids.sql.explain=ALL \
  --conf spark.rapids.sql.concurrentGpuTasks=1 \
  --conf spark.rapids.memory.pinnedPool.size=2G \
  --conf spark.sql.shuffle.partitions=8 \
  --conf spark.sql.files.maxPartitionBytes=512m \
  --conf spark.ui.showConsoleProgress=false \
  "$APP_JAR" \
  "$DATASET" labeled optimized 'c+' 7 gpu \
  2>&1 | tee "$LOG_DIR/test-dataframe-gpu.log"
```

这里使用 `local[8]` 是因为 Crater 已经给这个容器分配了一张 GPU，而本次只是单容器、单机的开发验证。暂时不使用项目里 `scripts/slurm` 下的脚本，因为 Crater 是网页/Kubernetes 式作业平台，不是让你在管理节点直接执行 `sbatch` 的 Slurm 工作流。

---

## 8. 怎样才算“真的在 GPU 上跑了”

下面四条要同时满足。

### 8.1 应用识别到 GPU 后端

日志应有：

```text
Backend       : gpu
RAPIDS enabled: true
```

这只说明插件参数已加载，还不能单独证明算子真的在 GPU 上运行。

### 8.2 没有 RAPIDS/CUDA 类加载错误

日志不能出现：

```text
ClassNotFoundException: com.nvidia.spark.SQLPlugin
NoClassDefFoundError
UnsupportedOperationException: Spark version
CudaException
UnsatisfiedLinkError
```

### 8.3 RAPIDS explain 显示 GPU 算子

在日志里搜索：

```bash
grep -E 'Gpu[A-Za-z]+|RAPIDS|NOT_ON_GPU|cannot run on GPU' "$LOG_DIR/test-dataframe-gpu.log" | head -n 100
```

应能看到部分 `Gpu...` 物理算子。`NOT_ON_GPU` 并不一定代表整个作业失败，它表示某个算子回退到了 CPU；要看核心的 join、aggregate、project、filter 等是否有 GPU 版本。

### 8.4 `nvidia-smi` 监控确实出现显存和利用率变化

监控日志中应当出现：

- 显存占用高于空闲基线；
- 某些采样点 GPU utilization 大于 0%；
- 最好能看到 Java 进程占用 GPU。

如果程序打印 `RAPIDS enabled: true`，但监控始终为 0%，且 explain 全部回退 CPU，就不能向导师说“已经用 GPU 加速”。

---

## 9. CPU 与 GPU 结果怎样核对

先提取关键结果：

```bash
grep -E 'Vertices:|Edges:|Match vertices:|Iterations:|Messages:|Max depth:|Avg depth:|Total states:|Max states per vertex:' "$LOG_DIR/test-dataframe-cpu.log"
```

```bash
grep -E 'Vertices:|Edges:|Match vertices:|Iterations:|Messages:|Max depth:|Avg depth:|Total states:|Max states per vertex:' "$LOG_DIR/test-dataframe-gpu.log"
```

第一次必须重点核对：

- 顶点数相同；
- 边数相同；
- 匹配顶点数相同；
- 迭代数相同；
- DataFrame CPU 与 GPU 的消息数相同；
- 总状态数和深度统计相同。

如果结果不一致，先停止性能比较。错误结果跑得再快也不是加速。

---

## 10. 从小图逐步换到真实数据

建议顺序：

1. `test.txt`：只有 5 条边，核对正确性；
2. `cit-HepPh.txt`：约 6.4 MB；
3. `lubm_graph.txt`：约 8.3 MB；
4. `livejournal_graph.txt`：约 14 MB；
5. `patents_graph.txt`：约 17 MB；
6. 最后再考虑 268 MB、1.0 GB、1.6 GB 的大文件。

不要第一次就上传整个 `/Users/liujiaxuan/graph-data`，也不要第一次就跑 Orkut。

换数据时只改 `DATASET`，例如：

```bash
DATASET=/home/liujx26/rpq-gpu/data/lubm_graph.txt
```

但查询不能盲目继续使用 `Q1`。必须先确认该数据集的边标签以及与之对应的正则查询。为了避免当前 `QueryMapper` 的历史问题，早期测试优先直接传原始正则表达式。

性能实验至少应包括：

- 相同容器镜像；
- 相同 CPU 核数和内存；
- 相同输入文件；
- 相同 DataFrame 算法、查询和迭代上限；
- CPU/GPU 各预热一次；
- CPU/GPU 各正式重复至少 3 次；
- 同时保留端到端时间、核心迭代时间、RAPIDS explain 和 GPU 监控日志。

---

## 11. 常见报错与处理

### `spark-submit: command not found`

原因：镜像只有 CUDA/Python，没有 Spark。

处理：换实验室的 Spark/RAPIDS 镜像；没有现成镜像时制作专用镜像。不要把这个问题当作代码错误。

### `java: command not found`

原因：镜像没有 JDK/JRE。

处理：换镜像或制作镜像。

### `ClassNotFoundException: com.nvidia.spark.SQLPlugin`

原因：`--jars` 路径错误，或插件 JAR 没有挂载进容器。

处理：执行 `ls -lh "$RAPIDS_PLUGIN_JAR"`，确认路径和文件名。

### Spark 版本不支持

原因：RAPIDS 会替换 Spark 内部执行计划，连 Spark 的补丁版本都可能影响兼容性。

处理：以 NVIDIA 对该 RAPIDS 版本的兼容矩阵为准，优先使用 Spark 3.5.1 + Scala 2.12 的匹配组合。

### `CudaException`、`UnsatisfiedLinkError`、cuDF 错误

原因：CUDA 分类、驱动、GPU 架构或 native library 不匹配。

处理：保留完整日志，不要反复换随机 JAR；核对驱动、CUDA、GPU 型号和 RAPIDS 版本。

### 程序显示 GPU，但运行反而更慢

小图属于正常现象：Spark 启动、JIT、GPU 初始化、数据搬运和 kernel 调度都有固定开销。必须用逐渐增大的图、预热和重复实验判断。

### 作业一直排队，后来被取消

Crater 的 Jupyter 作业排队超过 5 分钟无资源会自动取消。查看“空闲资源”，减少资源或换 GPU 型号后重建。

### GPU 作业被平台自动释放

如果 GPU 连续 2 小时利用率为 0，平台会告警；再过半小时仍为 0，平台会释放资源。调试结束应主动停止作业，不要占着 GPU 写代码或离开电脑。

### `OutOfMemoryError` 或 GPU OOM

先不要盲目加内存。保存日志，确认是 JVM 堆、Spark shuffle 还是 GPU 显存：

- JVM OOM：考虑增加 driver memory、调整分区或减少缓存；
- GPU OOM：先保持 `spark.rapids.sql.concurrentGpuTasks=1`，再减小批大小、增加分区；
- 输入太大：回到更小数据集定位。

### JAR 出现日志类冲突

约 242 MiB 的 assembly JAR 把 Spark 依赖也打进去了，而标准 `spark-submit` 通常会由运行环境提供 Spark。这在版本完全一致时可能可运行，但也可能产生类路径或 Log4j 冲突。因此本教程首选 287 KB 的 `graphpathquery_2.12-0.1.jar`。

若集群出现这类错误，下一步应生成“Spark 依赖为 provided”的集群专用瘦 JAR，而不是继续添加随机依赖。

---

## 12. 对当前代码质量必须保留的说明

本次 GPU 迁移是可运行性基础版，不等于论文算法已经严谨：

1. 当前深度更新保留“更大深度覆盖旧深度”的历史规则，不是典型的最短深度或首次访问语义；
2. 查询编号没有按数据集区分；
3. 当前时间统计仍需统一严格边界；
4. JVM 内存指标不等于 GPU 显存；
5. 新版 `Messages` 与旧 GraphX 版的统计口径不同；
6. 当前结果主要是匹配顶点集合，不是严格的 all-pairs RPQ 结果对。

因此，导师要求的“先挪到 GPU 上看看效果”可先做到：

- 小图 CPU/GPU 结果一致；
- 中等图成功运行；
- explain 证明核心算子进入 GPU；
- 有完整 GPU 监控；
- 有初步运行时间对比。

做到这里可以向导师汇报“基础迁移与可行性验证完成”。还不能直接汇报“算法被 GPU 显著加速”，更不能据此形成最终论文结论。

---

## 13. 结束后一定释放资源

1. 保存或下载 `/home/liujx26/rpq-gpu/logs` 中的日志；
2. 关闭正在运行的 `nvidia-smi --loop`；
3. 回到 Crater 作业详情页；
4. 点击“停止”；
5. 确认作业状态不再是“运行中”；
6. 在“我的作业”顶部确认已使用 GPU 数回到 0。

停止自己的作业只会释放自己申请的容器资源，不会关闭实验室物理服务器。不要在容器中执行关机、重启节点、修改驱动、删除公共空间等管理操作。

---

## 14. 第一次实际操作时应发回的信息

如果需要继续排查，把以下内容发给协助者，注意不要发密码、Cookie、Token 或私有镜像凭证：

1. 所选镜像的完整名称；
2. GPU 型号；
3. `/home/liujx26/rpq-gpu/logs/environment.txt`；
4. `test-dataframe-cpu.log`；
5. `test-dataframe-gpu.log`；
6. `test-gpu-monitor.csv`；
7. Crater 作业详情中的资源配置截图。

有了这些信息，才能准确判断下一步是修代码、换 JAR、换镜像，还是调整 Spark 配置。
