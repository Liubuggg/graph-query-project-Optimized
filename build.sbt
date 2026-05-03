name := "GraphPathQuery"

version := "0.1"

scalaVersion := "2.12.18"

// 如果 Maven Central 找不到，就加上这个备用仓库
resolvers += "Sonatype Releases" at "https://oss.sonatype.org/content/repositories/releases/"

libraryDependencies ++= Seq(
  "org.apache.spark" %% "spark-core" % "3.5.1",
  "org.apache.spark" %% "spark-sql" % "3.5.1",
  "org.apache.spark" %% "spark-graphx" % "3.5.1",
  "io.graphframes" %% "graphframes-spark3" % "0.11.0"  // 原来 "graphframes" % "0.10.0" 找不到了
)

assembly / mainClass := Some("main.Main")

assembly / assemblyMergeStrategy := {
  case PathList("META-INF", _*) => MergeStrategy.discard
  case _ => MergeStrategy.first
}