"""Recompute all 960 frozen review scores without raw answers or a model."""
import csv
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean

RESULTS = Path(__file__).resolve().parents[1] / "results"
DIMS = ("response", "evidence", "explanation", "calibration", "communication")


def read(name):
    with (RESULTS / name).open(encoding="utf8", newline="") as stream:
        return list(csv.DictReader(stream))


def check(actual, expected):
    if not math.isclose(actual, float(expected), abs_tol=1e-7):
        raise ValueError(f"Expected {expected}, calculated {actual}")


def scores(row):
    s, i, c, n = (int(row[k]) for k in ("S", "I", "C", "N"))
    grades = [int(row[k]) for k in DIMS]
    if min(s, i, c) < 0 or s+i+c != n or any(k not in range(5) for k in grades):
        raise ValueError("Invalid counts or rubric grades")
    a = 0 if not n or int(row["off_task"]) else 100 * max(0, (s-c)/n)
    b = 100 * sum(grades) / (4 * len(grades))
    return {"A": a, "B": b, "T": (a+b)/2}


def main():
    by_model = defaultdict(dict)
    questions = {}
    for row in read("answers.csv"):
        key, qid = row["key"], row["qid"]
        identity = (row["group"], row["condition"])
        if questions.setdefault(qid, identity) != identity or qid in by_model[key]:
            raise ValueError(f"Question mismatch or duplicate: {key} {qid}")
        result = scores(row)
        for field, value in result.items():
            check(value, row[field])
        by_model[key][qid] = result
    summary = read("scores.csv")
    if len(summary) != 12 or len(by_model) != 12 or len(questions) != 80:
        raise ValueError("Expected 12 groups and 80 questions")
    if len(set(r["key"] for r in summary)) != 12 or len({v[0] for v in questions.values()}) != 75:
        raise ValueError("Invalid model or paper coverage")
    for model in sorted(summary, key=lambda r: -float(r["T"])):
        data = by_model[model["key"]]
        if data.keys() != questions.keys() or len(data) != int(model["n"]):
            raise ValueError("Incomplete model results")
        for field in ("A", "B", "T"):
            check(mean(r[field] for r in data.values()), model[field])
        print(f'{model["model"]:<23} {float(model["T"]):6.2f}')
    print("Verified 960 answers across 75 papers.")


if __name__ == "__main__":
    main()
