import unittest
from physical_plan.research.online_pilot import signature


class PhysicalSignatures(unittest.TestCase):
    def test_slot_and_regex_parentheses_do_not_create_novelty(self):
        left="WALK 2 -1 0 1 0 1 0 all (([a][b]))\nWALK 4 2 1 3 1 0 0 all [c]\nOUTPUT 4 0 3\n"
        right="WALK 8 -1 0 1 0 1 0 all ([a])([b])\nWALK 1 8 1 3 1 0 0 all [c]\nOUTPUT 1 0 3\n"
        self.assertEqual(signature(left),signature(right))
        self.assertNotEqual(signature(left),signature(left.replace("0 1 0 all","0 0 0 all",1)))
        self.assertNotEqual(signature(left),signature(left.replace("1 0 1","1 1 1",1)))

    def test_union_dependency_slots_are_normalized(self):
        left="WALK 2 -1 0 1 0 0 0 all [a]\nWALK 3 -1 0 1 0 0 0 all [b]\nUNION 7 0 1 2 0 0 2 0 1 3 0 1\nOUTPUT 7 0 1\n"
        right=left.replace("WALK 2","WALK 8").replace("WALK 3","WALK 9").replace(
            "UNION 7 0 1 2 0 0 2 0 1 3","UNION 4 0 1 2 0 0 8 0 1 9").replace("OUTPUT 7","OUTPUT 4")
        self.assertEqual(signature(left),signature(right))


if __name__=="__main__":
    unittest.main()
