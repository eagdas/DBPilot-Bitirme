from collections import Counter
import unittest

from dbpilot_twin.confirm_read_throughput import CLIENTS, CONFIRM_TWINS, balanced_orders, diagnostic_order, repeated_plan


class ConfirmationPlanTests(unittest.TestCase):
    def test_long_plan_has_exact_mix_for_each_client(self):
        plan = repeated_plan(1200, 202612105)
        self.assertEqual(plan, repeated_plan(1200, 202612105))
        self.assertEqual(len(plan), CLIENTS)
        for client in plan:
            counts = Counter(client)
            self.assertEqual((counts[0] + counts[1], counts[2], counts[3]), (1080, 60, 60))
        with self.assertRaises(ValueError):
            repeated_plan(21, 202612105)

    def test_long_and_diagnostic_arm_orders_are_balanced(self):
        orders = balanced_orders(202612105)
        baseline, candidate = CONFIRM_TWINS
        self.assertEqual(Counter(pair[0] for pair in orders), {baseline: 3, candidate: 3})
        schedules = diagnostic_order()
        self.assertEqual(Counter(pair[0][1] for pair in schedules), {"light": 2, "dmv": 2})
        for mode in ("light", "dmv"):
            starts = [next(target for target, method in block if method == mode) for block in schedules]
            self.assertEqual(Counter(starts), {baseline: 2, candidate: 2})


if __name__ == "__main__":
    unittest.main()
