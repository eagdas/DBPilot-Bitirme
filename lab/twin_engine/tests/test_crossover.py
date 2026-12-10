from collections import Counter
from hashlib import sha256
import json
from math import exp
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from dbpilot_twin.safety import CROSSOVER_TWINS, SafetyError, Target
from dbpilot_twin.scientific.crossover import POLICY, allocations, analyze, balanced_blocks, derive_design, load_pilot, noise_comparison
from dbpilot_twin.scientific.runner import permit
from dbpilot_twin.twins import build_index


def block(physical, single, initial=0, seconds=3):
    return {"twin_first": initial, "rates": {"twin1": 400, "twin2": 400*exp(physical), "single1": 420, "single2": 420*exp(single)},
            "arm_seconds": dict.fromkeys(("twin1", "twin2", "single1", "single2"), seconds), "elapsed_s": 4*seconds+4}


class CrossoverTests(TestCase):
    def test_factorial_balance_and_serial_targets(self):
        cases = list(balanced_blocks(8, 7))
        self.assertEqual(cases, list(balanced_blocks(8, 7)))
        self.assertEqual(len(set(cases)), 8)
        for group in (cases[:4], cases[4:]):
            self.assertTrue(all(Counter(item[factor] for item in group) == {0: 2, 1: 2} for factor in range(3)))
        a, b = CROSSOVER_TWINS[Target.SOURCE]
        targets, order = allocations((a, b), 1, 0, 1)
        self.assertEqual([targets[k] for k in order], [a, a, b, a])
        with self.assertRaises(ValueError):
            list(balanced_blocks(7, 3))

    def test_bootstrap_distinguishes_reduction_and_increased_noise(self):
        data = [block(sign*(0.12+step/1000), 0.01+step/1000) for step, sign in enumerate((1,-1)*4)]
        # Küçük değişkenlik, dejenere bootstrap aralığını önler.
        data[-1]["rates"]["single2"] += 1
        less = noise_comparison(data, 3)
        self.assertEqual(less, noise_comparison(data, 3))
        self.assertEqual(less["decision"], "azalma")
        self.assertEqual(noise_comparison(data[:4], 3)["decision"], "belirsiz")
        worse = [block(0.01+step/1000, sign*(0.12+step/1000)) for step, sign in enumerate((1,-1)*4)]
        worse[-1]["rates"]["single2"] += 1
        self.assertEqual(noise_comparison(worse, 3)["decision"], "artış")

    def test_physical_effect_and_minimum_window_are_retained(self):
        data = [block(sign*(0.12+step/500), 0.01+step/1000, initial=step%2) for step, sign in enumerate((1,-1)*4)]
        self.assertEqual(analyze(data, 12)["physical_b_a"]["decision"], "kazanım")
        self.assertTrue(analyze(data, 12)["single_accepted"])
        data[0]["arm_seconds"]["single1"] = 0.01
        self.assertFalse(analyze(data, 12)["single_accepted"])

    def test_pilot_uses_bounded_correctly_sized_study(self):
        data = [block(0.12+step/100, (-1)**step*step/200) for step in range(4)]
        artifact = {"blocks": data, "analysis": analyze(data, 12), "setup_s": 60, "verification_s": 30, "diagnostic_s": 35}
        design = derive_design({"profiles": {"lab": artifact, "adventureworks": artifact}})
        self.assertLessEqual(design["budget_s"], POLICY["max_study_budget_s"])
        for item in design["profiles"].values():
            self.assertIn(item["blocks"], (8, 16))
            self.assertEqual(item["calls"] % 20, 0)

    def test_rejects_changed_or_out_of_scope_pilot(self):
        with TemporaryDirectory() as temporary:
            base = Path(temporary)
            path = base/"pilot-local/study.json"
            path.parent.mkdir()
            path.write_text(json.dumps({"phase": "pilot", "protocol": POLICY["protocol"], "status": "tamamlandı"}), encoding="utf-8")
            current = sha256(path.read_bytes()).hexdigest()
            path.with_name("sha256.json").write_text(json.dumps({"study.json": current}), encoding="utf-8")
            self.assertEqual(load_pilot(path, base)[1], current)
            path.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_pilot(path, base)
            with self.assertRaises(ValueError):
                load_pilot(path, base/"other")

    def test_crossover_is_rollback_only_and_rejects_index_build(self):
        for source, pair in CROSSOVER_TWINS.items():
            with self.assertRaises(SafetyError):
                permit(source, "rollback")
            for target in pair:
                permit(target, "rollback")
                with self.assertRaises(SafetyError):
                    permit(target, "commit")
                with self.assertRaises(SafetyError):
                    build_index(Mock(), target, "placeholder", None)
