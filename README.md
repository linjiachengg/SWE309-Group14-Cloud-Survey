# Company A customer survey

**SWE309 Cloud Computing · Group 14 · Part C**

Customers submit a Good, OK or Poor rating and receive a response ID. Staff can inspect a business day, find a receipt and export a CSV. The two implementations use synthetic responses.

| Directory | What to look for |
| --- | --- |
| [Local application](partc/) | React, FastAPI, SQLite, staff dashboard and XMDrive export workflow |
| [Cloud application](partc-cloud/) | Separate Cloud Run services, Cloud SQL for MySQL and a daily reporting job |
| [Batch processing](partc/batch/) | PySpark classification, deduplication, aggregation and partition tests |
| [Experimental evidence](evidence/) | Selected CSV files, verification metadata and recorded Spark results |

## Reproduce the results

Follow the [local setup](partc/README.md) first. The commands below run from `partc/` with a local Spark session. They use archived inputs and require no Google Cloud or XMDrive login.

```bash
source tools/env.sh
python -m pytest -q
python -m tools.check_counts
python -m batch.experiments --output runtime/results
```

The first two datasets test cleaning. The last two check independent exports against their recorded totals. Business dates use Malaysia time (UTC+8).

| Dataset | Input rows | Good | OK | Poor | Counted |
| --- | ---: | ---: | ---: | ---: | ---: |
| [A · Assignment Table 2](partc/fixtures/A.csv) | 12 | 5 | 3 | 2 | 10 |
| [B · Extended synthetic data](partc/fixtures/B.csv) | 40 | 15 | 11 | 8 | 34 |
| [C · XMDrive download, 21 Dec 2026](evidence/local/received/) | 3 | 1 | 1 | 1 | 3 |
| [D · Scheduled cloud export, 20 Dec 2026](evidence/cloud/responses.csv) | 6 | 3 | 2 | 1 | 6 |

### A and B · Cleaning and partition checks

Dataset B extends A by 28 rows. Filtering invalid ratings leaves 37 rows. Removing three duplicate submissions reduces the total to 34. The [four-partition audit](evidence/pyspark/B-4p/rows.csv) shows why the repeated ID `r07` must be checked across partitions. The single-partition run produces the same counts. Both runs use one machine.

The experiment command writes new results to `runtime/results/`. Compare them with the [recorded outputs](evidence/pyspark/) and the [fixed reference tables](partc/fixtures/reference/).

### C · Check the XMDrive round trip

Compare the original and downloaded bytes, then check the downloaded file against its export manifest and the three expected counts.

```bash
file=responses_2026-12-21_2c0b0e5a_3
cmp "../evidence/local/original/$file.csv" "../evidence/local/received/$file.csv"
python -m batch.ratings --dataset C \
  --input "../evidence/local/received/$file.csv" \
  --manifest "../evidence/local/original/$file.json" --expected 1 1 1
```

### D · Check the scheduled report

The 21 December job processed the previous business day. The [Cloud Run job](partc-cloud/jobs/daily.py) counts validated responses in Python. The following independent local PySpark check compares six receipt IDs and ratings with the exported rows and [daily summary](evidence/cloud/daily_summary.csv).

```bash
PYTHONPATH=. python ../partc-cloud/tests/dataset_d.py
```

Only the response ID and rating are retained from each cloud receipt. Live databases, staff credentials, request logs and replay keys are excluded.
