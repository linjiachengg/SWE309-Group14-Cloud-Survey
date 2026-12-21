"""Offline, one-file rating count. Run from partc with python -m batch.ratings --help."""

import argparse
from collections import Counter
from contextlib import contextmanager, redirect_stdout
import csv
from datetime import UTC, date, datetime
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import sys

RATINGS = ("Good", "OK", "Poor")
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
HEADER = ["response_id", "rating"]


def parse_csv(data: bytes) -> list[tuple[int, str, str]]:
    """Check structure only. Leave all rating and ID decisions to Spark."""
    reader = csv.reader(io.StringIO(data.decode("utf-8"), newline=""), strict=True)
    if next(reader, None) != HEADER:
        raise ValueError("Expected header: response_id,rating")
    records = []
    for number, fields in enumerate(reader, 1):
        if reader.line_num != number + 1 or len(fields) != 2 or fields == HEADER:
            raise ValueError(f"Invalid CSV structure at data row {number}")
        records.append((number, *fields))
    return records


def verify_manifest(data, manifest):
    """Authenticate neither the uploader nor the account. Check against the local snapshot."""
    if not isinstance(manifest, dict):
        raise ValueError("Expected a JSON object")
    digest = hashlib.sha256(data).hexdigest()
    if manifest.get("sha256") != digest or manifest.get("bytes") != len(data):
        raise ValueError("SHA-256 or byte count differs from the local export")
    day = date.fromisoformat(manifest["business_date"])
    tag, ymd, seq = manifest["snapshot"].split(".")
    if (not re.fullmatch(r"[0-9a-f]{8}", tag) or ymd != day.strftime("%Y%m%d")
            or not re.fullmatch(r"0|[1-9][0-9]*", seq)
            or manifest["filename"] != f"responses_{day}_{tag}_{seq}.csv"):
        raise ValueError("Inconsistent snapshot, business date or source filename")
    timestamp = datetime.fromisoformat(manifest["as_of_utc"])
    if timestamp.tzinfo is None or timestamp.utcoffset().total_seconds() != 0:
        raise ValueError("Expected a UTC snapshot timestamp")
    counts = manifest["counts"]
    if (not isinstance(counts, dict) or set(counts) != set(RATINGS)
            or any(type(n) is not int or n < 0 for n in counts.values())
            or type(manifest["total"]) is not int or sum(counts.values()) != manifest["total"]
            or manifest["total"] > int(seq)):
        raise ValueError("Inconsistent database totals")


def load_source(dataset, source, manifest_path):
    if not source.is_file() or source.suffix.lower() != ".csv":
        raise ValueError("Choose one CSV file")
    data = source.read_bytes()
    manifest = None
    if dataset in ("C", "local"):
        if dataset == "C" and source.resolve().parent.name != "received":
            raise ValueError("Dataset C requires the downloaded file in a received directory")
        if not manifest_path:
            raise ValueError("A local verification JSON file is required")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        verify_manifest(data, manifest)
    elif manifest_path or source.resolve() != (FIXTURES / f"{dataset}.csv").resolve():
        raise ValueError("Use the specified fixture only, without a manifest")
    return data, manifest


@contextmanager
def session():
    from pyspark.sql import SparkSession

    os.environ["SPARK_LOCAL_IP"] = "127.0.0.1"
    os.environ["PYSPARK_PYTHON"] = sys.executable
    spark = (SparkSession.builder.master("local[2]").appName("CompanyA-Ratings")
             .config("spark.driver.host", "127.0.0.1")
             .config("spark.driver.bindAddress", "127.0.0.1")
             .config("spark.ui.enabled", "false")
             .config("spark.ui.showConsoleProgress", "false")
             .config("spark.sql.shuffle.partitions", "4")
             .getOrCreate())
    spark.sparkContext.setLogLevel("ERROR")
    try:
        yield spark
    finally:
        spark.stop()


def environment(spark):
    sc = spark.sparkContext
    worker = sc.parallelize([0], 1).map(
        lambda _: (platform.python_version(), platform.machine())
    ).first()
    prop = sc._jvm.java.lang.System.getProperty
    return {
        "spark": spark.version, "master": sc.master,
        "java": prop("java.version"), "java_arch": prop("os.arch"),
        "driver_python": platform.python_version(), "driver_arch": platform.machine(),
        "worker_python": worker[0], "worker_arch": worker[1],
        "shuffle_partitions": spark.conf.get("spark.sql.shuffle.partitions"),
        "adaptive_execution": spark.conf.get("spark.sql.adaptive.enabled"),
    }


def input_frame(spark, records, partitions):
    from pyspark.sql import functions as F

    # Fixed source groups make r07 cross two input partitions deterministically.
    groups = [records] if partitions == 1 else [
        records[:4], records[4:8], records[8:12], records[12:]
    ]
    rdd = spark.sparkContext.parallelize(groups, len(groups)).flatMap(lambda part: part)
    frame = spark.createDataFrame(rdd, "row_number int, response_id string, rating string")
    return frame.withColumn("source_partition", F.spark_partition_id())


def classify(frame, business_ids, filter_only):
    from pyspark.sql import functions as F

    key = F.col("response_id")
    rating = F.col("rating")
    pattern = r"^R-[A-F0-9]{16}\z" if business_ids else r"^r[0-9]{2}\z"
    checked = frame.withColumn(
        "invalid",
        F.when(key.isNull() | ~key.rlike(pattern), "invalid_id")
         .when(rating.isNull() | ~rating.isin(*RATINGS), "invalid_rating"),
    )
    if filter_only:
        return checked.withColumn("decision", F.coalesce("invalid", F.lit("keep")))

    # Group only valid rows. Joining the minimum source line back gives a stable
    # audit trail, even if the same ID appears in multiple Spark partitions.
    by_id = (checked.where(F.col("invalid").isNull()).groupBy("response_id")
             .agg(F.countDistinct("rating").alias("variants"),
                  F.min("row_number").alias("first_row")))
    return checked.join(by_id, "response_id", "left").withColumn(
        "decision",
        F.when(F.col("invalid").isNotNull(), F.col("invalid"))
         .when(F.col("variants") > 1, "conflict")
         .when(F.col("row_number") != F.col("first_row"), "duplicate")
         .otherwise("keep"),
    )


def compute(spark, records, *, partitions=1, business_ids=False, filter_only=False):
    from pyspark.sql import functions as F

    frame = input_frame(spark, records, partitions)
    classified = classify(frame, business_ids, filter_only).cache()
    try:
        audit = sorted(classified.select(
            "row_number", "source_partition", "response_id", "rating", "decision"
        ).collect(), key=lambda row: row.row_number)
        counts = (classified.where(F.col("decision") == "keep")
                  .groupBy("rating").count())
        categories = spark.createDataFrame([(r,) for r in RATINGS], "rating string")
        totals = categories.join(counts, "rating", "left").fillna(0, subset=["count"])
        observed = {r.rating: r["count"] for r in totals.collect()}
        plan = io.StringIO()
        with redirect_stdout(plan):
            totals.explain()
    finally:
        classified.unpersist()

    decisions = Counter(row.decision for row in audit)
    sizes = Counter(row.source_partition for row in audit)
    invalid = decisions["invalid_rating"] + decisions["invalid_id"]
    kept = sum(observed.values())
    if (len(records) != invalid + decisions["conflict"] + decisions["duplicate"] + kept
            or decisions["keep"] != kept or set(observed) != set(RATINGS)):
        raise RuntimeError("Source and aggregate counts failed reconciliation")
    summary = {
        "input_rows": len(records), "invalid_rows": invalid, "valid_rows": len(records) - invalid,
        "conflict_ids": len({r.response_id for r in audit if r.decision == "conflict"}),
        "conflict_rows": decisions["conflict"], "duplicate_rows": decisions["duplicate"],
        "counted_rows": kept, "counts": {r: observed[r] for r in RATINGS},
        "partition_rows": [sizes[i] for i in range(partitions)],
        "r07_partitions": [r.source_partition for r in audit if r.response_id == "r07"],
    }
    return summary, audit, plan.getvalue()


def write_table(path, header, rows):
    with path.open("x", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def fixture_reference(name):
    with (FIXTURES / "expected.csv").open(encoding="utf-8") as f:
        row = next(r for r in csv.DictReader(f) if r["dataset"] == name)
    return {k: int(v) for k, v in row.items() if k != "dataset"}


def analyse(spark, dataset, data, output, *, manifest=None, expected=None,
            partitions=1, filter_only=False, runtime=None):
    """Compute one immutable run. Bad business exports only produce diagnostics."""
    if dataset in ("C", "local"):
        verify_manifest(data, manifest)
    if filter_only and dataset != "B":
        raise ValueError("B negative control only")
    records = parse_csv(data)
    key = "B-filter-only" if filter_only else dataset
    result, audit, plan = compute(spark, records, partitions=partitions,
                                  business_ids=manifest is not None, filter_only=filter_only)
    reference = fixture_reference(key) if dataset in ("A", "B") else {}
    if reference:
        expected = {k: reference[k] for k in RATINGS}
    digest = hashlib.sha256(data).hexdigest()
    now = datetime.now(UTC)
    directory = output / key / digest[:12] / now.strftime("%Y%m%dT%H%M%S%fZ")
    directory.mkdir(parents=True)
    check = []
    if reference and any(result[k] != n for k, n in reference.items() if k not in RATINGS):
        check.append("Exclusion counts differ from the fixture")
    if expected is not None and result["counts"] != expected:
        check.append("Counts differ from independent reference")
    if manifest:
        if result["counted_rows"] != len(records):
            check.append("Export contains invalid, conflicting or duplicate rows")
        if result["counts"] != manifest["counts"]:
            check.append("Counts differ from database snapshot")
    summary = dict(
        dataset=key, run_time_utc=now.isoformat(), input_sha256=digest,
        source={"C": "received file + original manifest (transfer verified separately)",
                "local": "local export only, no XMDrive transfer"}.get(dataset, "synthetic fixture"),
        business_date=manifest["business_date"] if manifest else None,
        snapshot=manifest["snapshot"] if manifest else None,
        reference=expected, database=manifest["counts"] if manifest else None,
        runtime=runtime or environment(spark), errors=check, **result,
    )
    (directory / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    (directory / "plan.txt").write_text(plan, encoding="utf-8")
    header = ["row_number", "source_partition", "response_id", "rating", "decision"]
    write_table(directory / "rows.csv", header, audit)
    write_table(directory / "exclusions.csv", header, (r for r in audit if r.decision != "keep"))
    write_table(
        directory / "comparison.csv", ["rating", "reference", "spark", "delta", "database"],
        ((r, expected[r] if expected else None, n, n - expected[r] if expected else None,
          manifest["counts"][r] if manifest else None) for r, n in result["counts"].items()),
    )
    print(f"{key}  {summary['source']}  SHA-256 {digest}")
    print(f"  Input partitions: {result['partition_rows']}  r07: {result['r07_partitions']}")
    print(f"  {len(records)} rows -> {result['valid_rows']} valid -> {result['counted_rows']} counted")
    print(f"  {result['counts']}  Diagnostics: {directory.relative_to(output)}")
    if check:
        raise ValueError("No counts.csv published. " + ". ".join(check))
    write_table(directory / "counts.csv", ["rating", "count"], result["counts"].items())
    return summary, directory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=["A", "B", "C", "local"], required=True)
    parser.add_argument("--input", required=True, type=Path, help="One UTF-8 survey CSV")
    parser.add_argument("--partitions", type=int, choices=[1, 4], default=1)
    parser.add_argument("--output", type=Path, default=Path("runtime/results"))
    parser.add_argument("--manifest", type=Path, help="Original verification file for local or C")
    parser.add_argument("--expected", type=int, nargs=3, metavar=("GOOD", "OK", "POOR"),
                        help="Independent counts for a business export")
    parser.add_argument("--filter-only", action="store_true", help="B negative control only")
    args = parser.parse_args()
    if args.filter_only and args.dataset != "B":
        parser.error("--filter-only is reserved for B")
    if args.expected and (args.dataset in ("A", "B") or min(args.expected) < 0):
        parser.error("Use nonnegative --expected counts for local or C only")
    if args.dataset == "C" and not args.expected:
        parser.error("Provide independent --expected GOOD OK POOR counts for C")
    try:
        data, manifest = load_source(args.dataset, args.input, args.manifest)
        expected = dict(zip(RATINGS, args.expected)) if args.expected else None
        with session() as spark:
            env = environment(spark)
            print("Runtime:", env)
            analyse(spark, args.dataset, data, args.output, manifest=manifest, expected=expected,
                    partitions=args.partitions, filter_only=args.filter_only, runtime=env)
    except (OSError, ValueError, TypeError, KeyError, csv.Error) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
