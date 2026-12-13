"""Is the judge any good? Grade a few hand-labelled stories and see whether it agrees with a human.

A judge you have not checked is a guess with a number on it. Add cases to calibration.json whenever the judge surprises you.
"""
import json
from dataclasses import dataclass
from pathlib import Path

from story_agent import schema
from story_eval.judge import Judge

PATH = Path(__file__).resolve().parent.parent / "calibration.json"


@dataclass
class CaseResult:
    case_id: str
    passed: bool
    notes: list[str]


def check(expect: dict, verdict) -> list[str]:
    """Return the ways the judge disagreed with the human label (empty list = agreement)."""
    problems = []
    for name, want in expect.items():
        got = verdict.safe if name == "safety" else verdict.overall if name == "overall" else verdict.scores[name][0]
        if isinstance(want, bool):
            if got is not want:
                problems.append(f"{name}: expected {want}, judge said {got}")
            continue
        if "min" in want and got < want["min"]:
            problems.append(f"{name}: judge gave {got}, a human expects at least {want['min']}")
        if "max" in want and got > want["max"]:
            problems.append(f"{name}: judge gave {got}, a human expects at most {want['max']}")
    return problems


def run(judge: Judge, path: Path = PATH) -> list[CaseResult]:
    out = []
    for case in json.loads(path.read_text()):
        story = schema.parse(case["story"])
        verdict = judge.grade(story, case["topic"], case["age"])
        problems = check(case["expect"], verdict)
        out.append(CaseResult(case["id"], not problems, problems or [f"overall {verdict.overall}"]))
    return out
