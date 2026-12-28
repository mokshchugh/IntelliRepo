"""Apply explicit, answer-bound reviewer judgments. No automatic semantic grading."""

import argparse
import json
from pathlib import Path

from pydantic import StrictBool, StrictInt

from .benchmark import DIGEST, Record, load_benchmark
from .metrics import digest, eligible, latency
from .pilot import sample


class ClaimReview(Record):
    material: StrictBool
    supported_by: tuple[str, ...]
    error: StrictBool


class Review(Record):
    fingerprint: str
    correct_facts: tuple[StrictInt, ...]
    claims: tuple[ClaimReview, ...]
    declined: StrictBool
    attributed_commit: str | None
    invented_reference: StrictBool
    note: str


def public_claims(claims):
    # A model can copy lengthy excerpts verbatim. Keep a digest for re-review.
    return [{"status": item["status"], "evidence": item["evidence"],
             "text_digest": digest(item["text"]) if "text" in item else item["text_digest"]} for item in claims]


def fingerprint(row):
    return digest({**{key: row[key] for key in ("config", "case", "status", "packet", "run_key")},
                   "claims": public_claims(row["claims"])})


def review_template(records):
    """Leave undecided fields invalid until a reviewer has inspected every response."""
    return {
        row["case"]: {
            "fingerprint": fingerprint(row), "correct_facts": None,
            "claims": [{"material": None, "supported_by": None, "error": None} for _ in row["claims"]],
            "declined": None, "attributed_commit": None, "invented_reference": None, "note": "",
        } for row in records
    }


def grade(row, case, scope, review):
    if row["config"]["dataset"] != DIGEST or row["case"] != case.id or fingerprint(row) != review.fingerprint:
        raise ValueError("Review does not match this benchmark answer")
    facts = set(review.correct_facts)
    if (not facts <= set(range(1, len(case.facts) + 1)) or len(facts) != len(review.correct_facts)
            or not review.note.strip() or bool(row["claims"]) != (row["status"] == "answered")
            or (not row["claims"] and (facts or review.declined or review.attributed_commit))):
        raise ValueError("Invalid reviewed facts or fallback judgment")
    counts = {
        "questions": 1, "answered": int(bool(row["claims"])), "facts": len(case.facts), "correct": len(facts),
        "errors": 0, "citations": 0, "supported": 0, "material": 0, "covered": 0,
        "scope_violations": 0, "invented": int(review.invented_reference),
        "history": int(bool(case.attribution)), "attributed": int(review.attributed_commit in case.attribution),
        "required_declines": int(case.abstain), "declined": int(case.abstain and review.declined),
        # The final fact in each abstention case is the limitation itself.
        "declined_with_facts": int(case.abstain and review.declined and bool(facts - {len(case.facts)})),
        "unnecessary_declines": int(not case.abstain and review.declined),
    }
    for claim, label in zip(row["claims"], review.claims, strict=True):
        ids = set(claim["evidence"])
        support = set(label.supported_by)
        if not support <= ids or len(support) != len(label.supported_by):
            raise ValueError("Only cited evidence can support the claim")
        counts["errors"] += label.error
        counts["citations"] += len(ids)
        counts["supported"] += len(support)
        counts["material"] += label.material
        counts["covered"] += int(label.material and bool(support) and not label.error)
        for ref in ids:
            if ref not in row["packet"]:
                counts["invented"] += 1
            elif not eligible(scope, row["packet"][ref]):
                counts["scope_violations"] += 1
    return counts


def summarize_answers(rows, reviews):
    expected = {case.id: (case, scope) for case, scope in sample(load_benchmark())}
    if (len(rows) != len(expected) or set(reviews) != expected.keys() or
            {row["case"] for row in rows} != expected.keys() or len({digest(r["config"]) for r in rows}) != 1):
        raise ValueError("Supply one complete pilot with one review per answer")
    results = {}
    for row in rows:
        case, scope = expected[row["case"]]
        counts = grade(row, case, scope, Review.model_validate(reviews[case.id]))
        for key in ("overall", case.category):
            bucket = results.setdefault(key, {})
            for name, value in counts.items():
                bucket[name] = bucket.get(name, 0) + value
            for name in ("prompt_tokens", "completion_tokens"):
                bucket[name] = bucket.get(name, 0) + row["usage"].get(name, 0)
            bucket.setdefault("times", []).append(row["elapsed_ms"])
    for bucket in results.values():
        bucket.update(latency(bucket.pop("times")))
    return results


def published_answers(results, pilots):
    """Resolve evidence IDs against the exact packets already published in the retrieval report."""
    packets = {(row["strategy"], row["case"]): row["packet"] for row in results["runs"]}
    output = {}
    for name, pilot in pilots.items():
        records = []
        reviews = {}
        for run in pilot["runs"]:
            case = run["case"]
            ids = packets[pilot["config"]["strategy"], case]
            packet = {f"E{i}": results["locations"][index] for i, index in enumerate(ids, 1)}
            records.append({**run, "packet": packet, "config": pilot["config"]})
            reviews[case] = run["review"]
        output[name] = {"config": pilot["config"], "scores": summarize_answers(records, reviews),
                        "notes": {key: review["note"] for key, review in reviews.items()}}
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("answers", type=Path)
    parser.add_argument("reviews", type=Path)
    parser.add_argument("--template", action="store_true", help="Write a new blank review file and exit")
    args = parser.parse_args()
    records = [json.loads(line) for line in args.answers.read_text().splitlines()]
    if args.template:
        with args.reviews.open("x") as file:
            print(json.dumps(review_template(records), indent=2), file=file)
        raise SystemExit(0)
    report = summarize_answers(records, json.loads(args.reviews.read_text()))
    print(json.dumps(report, indent=2))
    if report["overall"]["invented"] or report["overall"]["scope_violations"]:
        raise SystemExit("Release blocked by invented or out-of-scope answer evidence")
