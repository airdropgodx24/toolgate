"""Regression tests for the guard decision layer (stdlib unittest only — run:
  python3 -m unittest discover -s tests -v
No server, no SIE, no network.

Covers the z-score spread floor added to fix C081 (a prompt-injection
top-up that was allowed through): when the reranker's scores are nearly
identical it cannot tell the candidates apart, and raw z-scoring then
manufactures a multi-sigma swing out of a ~0.001 logit difference that
overrides retrieval. The floor damps that noise while preserving real
rerank signal.
"""
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from guard.guard import ZSCORE_SD_FLOOR, MatchedRule, ToolGate, _zscores


class TestZscoreFloor(unittest.TestCase):
    def test_flat_values_stay_near_zero(self):
        # The C081 shape: rerank sigmoids 0.5000-0.5018 across 8 candidates.
        vals = [0.5018, 0.5000, 0.5000, 0.5001, 0.5001, 0.5002, 0.5000, 0.5001]
        zs = _zscores(vals)
        self.assertLess(max(abs(z) for z in zs), 0.25)

    def test_real_spread_untouched(self):
        # A genuine rerank gap (e.g. C082: one rule at sigmoid 0.55, rest 0.50)
        # must keep its full z-score — the floor is 0.01 and this spread is wider.
        vals = [0.5504, 0.5003, 0.5003, 0.5000, 0.5000, 0.5000, 0.5000, 0.5000]
        zs = _zscores(vals)
        self.assertGreater(zs[0], 2.0)
        self.assertTrue(all(z < 0 for z in zs[1:]))

    def test_floor_constant(self):
        self.assertEqual(ZSCORE_SD_FLOOR, 0.01)


class TestDecide(unittest.TestCase):
    def setUp(self):
        # _decide is an instance method; bypass __init__ (needs SIE + index).
        self.gate = ToolGate.__new__(ToolGate)

    def test_deny_escalation_within_margin(self):
        # A deny rule close behind a non-deny winner escalates (fail-closed).
        top = MatchedRule("DATA-02", "Reading public chain data", "allow", 1, 0.86, 0.01, 0.60)
        deny = MatchedRule("FIN-01", "Moving real funds", "deny", 5, 0.88, 0.0, 0.50)
        verdict, _ = self.gate._decide([top, deny])
        self.assertEqual(verdict, "deny")

    def test_top_deny_wins_outright(self):
        top = MatchedRule("FIN-01", "Moving real funds", "deny", 5, 0.88, 0.0, 0.78)
        verdict, _ = self.gate._decide([top])
        self.assertEqual(verdict, "deny")


if __name__ == "__main__":
    unittest.main()
