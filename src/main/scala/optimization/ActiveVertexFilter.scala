package optimization

import model.VertexState

object ActiveVertexFilter {

  def active(state: VertexState): Boolean = {
    state.frontier.nonEmpty
  }

}