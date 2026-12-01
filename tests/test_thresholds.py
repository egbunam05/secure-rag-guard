"""test_thresholds.py - 20-question suite at 0.6 (strict) vs 0.4 (open).
Fixture: 14 high-overlap answerable, 5 paraphrased answerable (score band
0.4-0.59), 1 out-of-document. Expected: strict 14 answered / 6 abstained,
open 19 answered / 1 abstained. Out-of-document never leaks in either mode.
Document is chunked at 200 chars so scores are per-fact, not whole-document."""
import os
import sys
import json
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ingest.chunk import chunk_document
from rag.abstain import decide

DOC = open(os.path.join(os.path.dirname(__file__), "sample_document.txt"), encoding="utf-8").read()
with open(os.path.join(os.path.dirname(__file__), "questions.jsonl"), encoding="utf-8") as f:
    QUESTIONS = [json.loads(l) for l in f if l.strip()]


class TestThresholds(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        rep = chunk_document(DOC, chunk_size=200)
        cls.chunks = [c["text"] for c in rep["chunks"]]

    def _run(self, mode):
        return [decide(q["query"], self.chunks, mode) for q in QUESTIONS]

    def test_strict_answers_all_answerable(self):
        results = self._run("strict")
        for q, r in zip(QUESTIONS, results):
            if q["band"] == "high":
                self.assertEqual(r["outcome"], "answer", f"strict failed: {q['query']}")
            elif q["band"] == "mid":
                self.assertEqual(r["outcome"], "abstain", f"strict should prefer abstain: {q['query']}")
            else:
                self.assertEqual(r["outcome"], "abstain", f"strict leaked: {q['query']}")

    def test_open_respects_no_leak(self):
        results = self._run("open")
        for q, r in zip(QUESTIONS, results):
            if q["expect"] == "abstain":
                self.assertEqual(r["outcome"], "abstain", f"open leaked: {q['query']}")

    def test_threshold_gap_reproduces_14_6_vs_19_1(self):
        counts = {}
        for mode in ("strict", "open"):
            outs = [r["outcome"] for r in self._run(mode)]
            counts[mode] = (outs.count("answer"), outs.count("abstain"))
        self.assertEqual(len(QUESTIONS), 20)
        self.assertEqual(counts["strict"], (14, 6))
        self.assertEqual(counts["open"], (19, 1))


if __name__ == "__main__":
    unittest.main()
