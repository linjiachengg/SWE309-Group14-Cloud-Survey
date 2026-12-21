"""Recount the archived scheduled export offline using the local Spark pipeline."""
import csv
import hashlib
import json
from pathlib import Path

from batch.ratings import compute, parse_csv, session


def verify():
    archive = Path(__file__).resolve().parents[2] / "evidence" / "cloud"
    data = (archive / "responses.csv").read_bytes()
    reference = json.loads((archive / "pyspark-check.json").read_text())
    if hashlib.sha256(data).hexdigest() != reference["input_sha256"]:
        raise ValueError("Scheduled export differs from the recorded input")
    receipts = json.loads((archive / "cloud-receipts.json").read_text())
    expected = {r["receipt"]["response_id"]: r["receipt"]["rating"] for r in receipts}
    rows = parse_csv(data)
    if len(rows) != 6 or len(expected) != 6 or {rid: rating for _, rid, rating in rows} != expected:
        raise ValueError("Scheduled export differs from the six receipts")
    with (archive / "daily_summary.csv").open(newline="") as stream:
        daily = {r["rating"]: int(r["count"]) for r in csv.DictReader(stream)}
    with session() as spark:
        result, audit, _ = compute(spark, rows, business_ids=True)
    if not all(r.decision == "keep" for r in audit):
        raise ValueError("Unexpected exclusions in the scheduled export")
    if not result["counts"] == daily == reference["counts"] == {"Good": 3, "OK": 2, "Poor": 1}:
        raise ValueError("Daily report and PySpark totals differ")
    print("Dataset D verified against receipts, export and daily report", daily)


if __name__ == "__main__":
    verify()
