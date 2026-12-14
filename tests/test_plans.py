import unittest

from apogee.plans import caps_for_plan


class PlanTests(unittest.TestCase):
    def test_free_defaults(self):
        caps = caps_for_plan("free")
        self.assertEqual(caps["messages_per_day"], 30)
        self.assertEqual(caps["max_tool_rounds"], 8)

    def test_overrides(self):
        caps = caps_for_plan("pro", {"messages_per_day": 10})
        self.assertEqual(caps["messages_per_day"], 10)
        self.assertEqual(caps["tool_calls_per_day"], 300)

    def test_unknown_plan(self):
        with self.assertRaises(ValueError):
            caps_for_plan("enterprise")


if __name__ == "__main__":
    unittest.main()
