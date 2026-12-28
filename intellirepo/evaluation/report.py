"""Read the checked-in public benchmark only. No user query or private trace is loaded."""

from functools import lru_cache
import json

from .benchmark import DATA, DIGEST, load_benchmark
from .metrics import summarize
from .review import published_answers


@lru_cache(maxsize=2)
def published(profile="minilm"):
    data = load_benchmark()
    results_file, answers_file = {
        "minilm": ("results.json", "answers.json"),
        "jina": ("jina.json", "coder.json"),
    }[profile]
    results = json.loads((DATA / results_file).read_text())
    if results["config"]["sha256"] != DIGEST:
        raise ValueError("The published report is for a different benchmark")
    pilots = published_answers(results, json.loads((DATA / answers_file).read_text()))
    cases = {case.id: case for case in data.cases}
    tables = {}
    for split in ("all", "development", "held_out"):
        group = {key: c for key, c in cases.items() if split in ("all", c.split)}
        tables[split] = {
            category: summarize({k: c for k, c in group.items() if category in ("all", c.category)}, results["runs"])
            for category in ["all", *sorted({c.category for c in group.values()})]
        }
    return {
        **results, "tables": tables, "pilots": pilots,
        "cases": {key: c.model_dump(mode="json") for key, c in cases.items()},
        "scopes": {key: s.model_dump(mode="json") for key, s in data.scopes.items()},
    }
