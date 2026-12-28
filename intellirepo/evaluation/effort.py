"""Summarize paired, source-verified developer timings from a private JSONL log."""

import argparse
import json
from pathlib import Path
from statistics import median
from typing import Literal

from pydantic import Field, StrictBool

from .benchmark import Record, load_benchmark
from .metrics import latency


class Trial(Record):
    participant: str = Field(min_length=1)
    case: str
    workflow: Literal["git", "intellirepo"]
    order: Literal[1, 2]
    find_seconds: float = Field(ge=0, allow_inf_nan=False)
    verify_seconds: float = Field(ge=0, allow_inf_nan=False)
    verified: StrictBool


def summarize_trials(records):
    valid = {case.id for case in load_benchmark().cases}
    pairs = {}
    for record in records:
        trial = Trial.model_validate(record)
        pair = pairs.setdefault((trial.participant, trial.case), {})
        if trial.case not in valid or trial.workflow in pair:
            raise ValueError("Unknown benchmark case or duplicate trial")
        pair[trial.workflow] = trial
    if not pairs or any({v.order for v in pair.values()} != {1, 2} for pair in pairs.values()):
        raise ValueError("Each developer and case needs both workflows with distinct orders")
    successful = [pair for pair in pairs.values() if all(trial.verified for trial in pair.values())]
    output = {"pairs": len(pairs), "verified_pairs": len(successful)}
    for workflow in ("git", "intellirepo"):
        group = [pair[workflow] for pair in successful]
        output[workflow] = {
            "verified": sum(pair[workflow].verified for pair in pairs.values()),
            "find": latency([trial.find_seconds * 1000 for trial in group]),
            "verify": latency([trial.verify_seconds * 1000 for trial in group]),
            "total": latency([(trial.find_seconds + trial.verify_seconds) * 1000 for trial in group]),
        }
    saved = [pair["git"].find_seconds + pair["git"].verify_seconds -
             pair["intellirepo"].find_seconds - pair["intellirepo"].verify_seconds for pair in successful]
    output["median_seconds_saved"] = median(saved) if saved else None
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize_trials(json.loads(row) for row in args.log.read_text().splitlines()), indent=2))
