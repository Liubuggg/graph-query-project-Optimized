package optimization

import model.VertexState

object FrontierManager {

  def isActive(
      state: VertexState
  ): Boolean = {

    state.states.nonEmpty

  }

}