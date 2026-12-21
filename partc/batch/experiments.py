"""Reproduce offline A/B evidence and controls without touching the survey database."""

import argparse
import csv
from datetime import UTC, datetime
import json
from pathlib import Path

from .ratings import FIXTURES, analyse, environment, session, write_table


def hand_trace_check(folder):
    # Input splits follow Table 2. Check against the independent reference, not a second Spark job.
    with (folder / "rows.csv").open(encoding="utf-8") as rows:
        audit = list(csv.DictReader(rows))
    if [(int(r["row_number"]), r["decision"]) for r in audit if r["decision"] != "keep"] != [
        (10, "duplicate"), (12, "invalid_rating")
    ]:
        raise ValueError("Unexpected Table 2 exclusions")
    with (FIXTURES / "A-splits.csv").open(encoding="utf-8") as splits:
        groups = list(csv.DictReader(splits))
    mapping = []
    for group in groups:
        for row in audit[int(group["first_row"]) - 1:int(group["last_row"])]:
            if row["decision"] == "keep":
                mapping.append((group["split"], row["response_id"], row["rating"], 1))
    write_table(folder / "map.csv", ["split", "response_id", "key", "value"], mapping)
    write_table(folder / "shuffle.csv", ["key", "grouped_values", "sum"], (
        (label, [v for _, _, k, v in mapping if k == label], sum(v for _, _, k, v in mapping if k == label))
        for label in ("Good", "OK", "Poor")
    ))


def experiments(output):
    a = (FIXTURES / "A.csv").read_bytes()
    b = (FIXTURES / "B.csv").read_bytes()
    if not b.startswith(a):
        raise ValueError("B must retain Table 2 in full")
    runs = []
    with session() as spark:
        env = environment(spark)
        print("Runtime:", env)

        def run(name, data, **options):
            summary, folder = analyse(spark, name, data, output, runtime=env, **options)
            runs.append({"run": str(folder.relative_to(output)), "counts": summary["counts"]})
            return summary, folder

        _, folder = run("A", a)
        hand_trace_check(folder)
        run("B", b)
        parallel, _ = run("B", b, partitions=4)
        if parallel["partition_rows"] != [4, 4, 4, 28] or parallel["r07_partitions"] != [1, 2]:
            raise ValueError("The r07 cross-partition control was not exercised")
        run("B", b, partitions=4, filter_only=True)
        for name, data, expected in [
            ("conflict", b + b"r12,Poor\n", (14, 11, 8)),
            ("invalid_copy", b + b"r12,Gd\n", (15, 11, 8)),
            ("empty", b"response_id,rating\n", (0, 0, 0)),
            ("only_ok", b"response_id,rating\nr01,OK\nr02,OK\n", (0, 2, 0)),
        ]:
            _, case = run(name, data, expected=dict(zip(("Good", "OK", "Poor"), expected)))
            (case / "input.csv").write_bytes(data)
    target = output / datetime.now(UTC).strftime("experiments-%Y%m%dT%H%M%S%fZ.json")
    target.write_text(json.dumps(runs, indent=2) + "\n", encoding="utf-8")
    print(f"All {len(runs)} fixture and control runs passed. Index: {target.name}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, default=Path("runtime/results"))
    experiments(cli.parse_args().output)
