package engine.async

case class AsyncMessage(
  vertex: Long,
  state: Int,
  depth: Int
)