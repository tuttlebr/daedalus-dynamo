import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from measure_context_edits import measure


class ContextEditsTest(unittest.TestCase):
    def test_prior_suffix_and_new_tail(self):
        row = measure([1, 2, 3, 4, 5], [1, 2, 3, 4, 5, 8], [1, 9, 4, 5, 8])
        self.assertEqual((row["prefix_tokens"], row["eligible_suffix_tokens"]), (1, 2))
        self.assertEqual(row["prefix_only_prefill_tokens"], 4)

    def test_new_or_cold_inputs_offer_no_suffix(self):
        for previous in ([], [1, 2]):
            self.assertEqual(
                measure(previous, [1, 2, 3, 4], [1, 2, 8, 4])["eligible_suffix_tokens"],
                0,
            )

    def test_unchanged_append_and_overlapping_repetitions(self):
        self.assertEqual(measure([8], [8, 8], [8, 8])["eligible_suffix_tokens"], 0)
        self.assertEqual(
            measure([8, 8, 8], [8, 8, 8], [8, 8])["eligible_suffix_tokens"], 0
        )
        self.assertEqual(
            measure([1, 2, 3], [1, 2, 3], [1, 9])["eligible_suffix_tokens"], 0
        )

    def test_menu_change_keeps_possible_historical_match_in_ceiling(self):
        row = measure([8, 2, 3, 4, 5], [1, 2, 3, 4, 5, 9], [1, 6, 4, 5, 9])
        self.assertEqual(row["eligible_suffix_tokens"], 0)
        self.assertEqual(row["contiguous_ceiling_tokens"], 2)
