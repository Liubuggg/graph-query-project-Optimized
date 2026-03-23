package model

import scala.collection.mutable

case class Message(
  states: mutable.Map[Int, Int]
)