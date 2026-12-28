"""Frozen Git oracle, metric semantics, report integrity and reviewer checks."""

from collections import Counter
from dataclasses import replace
from importlib.util import find_spec
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.retry_history import create_repository


@unittest.skipUnless(all(find_spec(name) for name in ("pydantic", "sqlalchemy", "psycopg", "alembic", "httpx")),
                     "Install requirements.txt to run benchmark tests")
class EvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from intellirepo.evaluation.benchmark import load_benchmark

        cls.data = load_benchmark()
        cls.cases = {case.id: case for case in cls.data.cases}

    def test_oracle_checks_pins_labels_and_grouped_split(self):
        from intellirepo.evaluation.benchmark import DATA, Repository, load_benchmark, verify_repository

        self.assertEqual(Counter(c.split for c in self.cases.values()), {"development": 20, "held_out": 30})
        starters = json.loads((DATA.parent / "retry_answer_keys.json").read_text())
        for original in starters["cases"]:
            case = self.cases[original["id"]]
            self.assertEqual((case.question, case.split), (original["question"], "development"))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "retry"
            create_repository(path, include_decoy=True)
            self.assertEqual(verify_repository(self.data, "retry", Repository(path)), 42)
            modified = self.data.model_copy(deep=True)
            modified.repositories["retry"].refs["refs/heads/main"] = "0" * 40
            with self.assertRaisesRegex(ValueError, "Moved"):
                verify_repository(modified, "retry", Repository(path))
            changed = Path(directory) / "other.json"
            changed.write_bytes((DATA / "v1.json").read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "Frozen"):
                load_benchmark(changed)

    def test_group_credit_parent_identity_and_boundaries(self):
        from intellirepo.evaluation.metrics import first_ranks, matches, scores

        case = self.cases["introduced-and-documented"]
        first, second = [a.model_dump(mode="json") for a in case.evidence[0].alternatives]
        self.assertEqual(first_ranks(case, [second, first, second]), [1, None, None])
        self.assertFalse(matches(case.evidence[0].alternatives[0], {**first, "parent_number": 7}))
        source = self.cases["implementation-at-v1.1"].evidence[0].alternatives[0]
        address = source.model_dump(mode="json")
        self.assertFalse(matches(source, {**address, "lines": [2, 3]}))
        self.assertTrue(matches(source, {**address, "lines": [1, 5]}))
        self.assertEqual(scores(case, [1, 2, 3]), dict(recall_at_5=1, mrr=1, ndcg_at_10=1))
        partial = scores(case, [5, 6, 11])
        self.assertAlmostEqual(partial["recall_at_5"], 1 / 3)
        self.assertAlmostEqual(partial["mrr"], 0.2)
        self.assertAlmostEqual(partial["ndcg_at_10"],
                               (7 / math.log2(6) + 7 / math.log2(7)) / (7 + 7 / math.log2(3) + 1.5))
        self.assertFalse(any(scores(case, [None] * 3).values()))

    def test_candidate_packet_and_parent_escape(self):
        from intellirepo.evidence import Retrieval, Revision
        from intellirepo.evaluation.metrics import eligible, scope_checks

        scope = self.data.scopes["old"]
        history = scope.allowed["target"]
        bad = {"side": "target", "commit": scope.forbidden[0]}
        result = Retrieval("retry", 1, "snapshot", "reachable", (Revision("target", "v1.0", history[0], history),),
                           {}, (), (), trace={"sides": [{"candidates": [bad]}], "packet": []})
        self.assertEqual(scope_checks(scope, result)["scope_violations"], 1)
        self.assertEqual(scope_checks(scope, replace(result, trace={"sides": [], "packet": [bad]}))["trace_mismatch"], 1)
        history = self.data.scopes["release-history"]
        self.assertFalse(eligible(history, {"side": "change", "commit": history.allowed["target"][0],
                                            "parent": history.forbidden[0]}))
        comparison = self.data.scopes[self.cases["compare-tags"].scope]
        self.assertFalse(eligible(comparison, {"side": "before", "commit": comparison.allowed["after"][0]}))

    def test_latency_effort_and_regression_deltas(self):
        from intellirepo.evaluation.__main__ import compare
        from intellirepo.evaluation.effort import summarize_trials
        from intellirepo.evaluation.metrics import latency

        self.assertEqual(latency(list(range(1, 21))), {"n": 20, "median_ms": 10.5, "p95_ms": 19})
        first = {"participant": "a", "case": "old-implementation", "order": 1, "workflow": "git",
                 "find_seconds": 30, "verify_seconds": 10, "verified": True}
        second = {**first, "order": 2, "workflow": "intellirepo", "find_seconds": 10}
        self.assertEqual(summarize_trials([first, second])["median_seconds_saved"], 20)
        self.assertIsNone(summarize_trials([first, {**second, "verified": False}])["median_seconds_saved"])
        with self.assertRaises(ValueError):
            summarize_trials([first])
        row = {"strategy": "R0", "case": "old-implementation", "ranks": [1, 2], "ranking": "a"}
        before = {"config": {}, "runs": [row]}
        after = {"config": {}, "runs": [{**row, "ranks": [1, 6]}]}
        self.assertEqual(compare(before, after, self.cases)[0]["regressed"], ["recall_at_5", "ndcg_at_10"])
        with self.assertRaises(ValueError):
            compare(before, {**after, "runs": []}, self.cases)

    def test_bundled_matrix_recomputes_from_locations(self):
        from intellirepo.evaluation.benchmark import DATA, DIGEST
        from intellirepo.evaluation.metrics import first_ranks
        from intellirepo.retrieval_config import STRATEGIES

        for name in ("fixture", "results", "jina", "jina05-qwen", "jina15", "jina15-qwen"):
            data = json.loads((DATA / f"{name}.json").read_text())
            self.assertEqual(data["config"]["sha256"], DIGEST)
            self.assertEqual(len(data["runs"]), 300)
            self.assertEqual({(r["case"], r["strategy"]) for r in data["runs"]},
                             {(key, strategy) for key in self.cases for strategy in STRATEGIES})
            if name != "fixture":
                for row in data["runs"]:
                    packet = [data["locations"][key] for key in row["packet"]]
                    self.assertEqual(row["ranks"], first_ranks(self.cases[row["case"]], packet))
                    self.assertEqual(row["scope_violations"] + row["invalid_references"] + row["trace_mismatch"], 0)

    def test_reviews_bound_to_answer_and_scoped_citations(self):
        from intellirepo.evaluation.benchmark import DIGEST
        from intellirepo.evaluation.review import Review, fingerprint, grade

        case = self.cases["implementation-at-v1.1"]
        scope = self.data.scopes[case.scope]
        address = case.evidence[0].alternatives[0].model_dump(mode="json")
        row = {"config": {"dataset": DIGEST}, "case": case.id, "run_key": "test", "status": "answered",
               "claims": [{"status": "observed", "text": "Example", "evidence": ["E1", "E2"]}],
               "packet": {"E1": address, "E2": {**address, "commit": scope.forbidden[0]}}}
        review = Review(fingerprint=fingerprint(row), correct_facts=[1], note="One source supports the claim",
                        declined=False, attributed_commit=None, invented_reference=False,
                        claims=[{"material": True, "error": False, "supported_by": ["E1"]}])
        counts = grade(row, case, scope, review)
        self.assertEqual((counts["correct"], counts["facts"]), (1, 3))
        self.assertEqual((counts["covered"], counts["supported"], counts["citations"]), (1, 1, 2))
        self.assertEqual(counts["scope_violations"], 1)
        row["claims"][0]["text"] = "Edited"
        with self.assertRaisesRegex(ValueError, "Review"):
            grade(row, case, scope, review)
        del row["packet"]["E2"]
        counts = grade(row, case, scope, review.model_copy(update={"fingerprint": fingerprint(row)}))
        self.assertEqual(counts["invented"], 1)

    def test_reviewed_pilots_have_complete_counts(self):
        from intellirepo.evaluation.report import published

        pilots = {**published()["pilots"], **published("jina")["pilots"], **published("jina05-qwen")["pilots"]}
        self.assertEqual(len(pilots), 7)
        for profile in ("jina15", "jina15-qwen"):
            self.assertEqual(published(profile)["pilots"], {})
        for pilot in pilots.values():
            totals = pilot["scores"]["overall"]
            self.assertEqual((totals["questions"], totals["facts"], totals["history"]), (10, 23, 2))
            self.assertEqual(totals["required_declines"], 3)
            self.assertEqual(totals["invented"] + totals["scope_violations"], 0)
            limit = pilot["config"]["output_limit"]
            self.assertIn(limit, (384, 800))
            self.assertLessEqual(totals["completion_tokens"], 10 * limit)
            self.assertEqual(len(pilot["notes"]), 10)

    def test_qwen_reranking_preserves_the_smaller_jina_index(self):
        from intellirepo.evaluation.report import published
        from intellirepo.llama import QWEN35, RERANKER

        baseline, trial = published("jina"), published("jina05-qwen")
        self.assertEqual(baseline["config"]["embedding"], trial["config"]["embedding"])
        self.assertEqual(trial["config"]["reranker"]["revision"], RERANKER.sha256)
        pilot, = trial["pilots"].values()
        self.assertEqual(pilot["config"]["sha256"], QWEN35.sha256)
        self.assertEqual(pilot["config"]["output_limit"], 800)
        for role in ("embedding", "reranker"):
            self.assertEqual(pilot["config"][role], trial["config"][role])

    def test_malformed_onnx_files_are_never_loaded(self):
        from examples.benchmark_models import download

        with TemporaryDirectory() as root:
            folder = Path(root) / "embedding"
            folder.mkdir()
            (folder / "tokenizer.json").write_text("corrupt")
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                download(Path(root))
