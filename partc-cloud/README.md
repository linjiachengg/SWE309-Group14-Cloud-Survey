# Google Cloud implementation

The public survey and staff dashboard use separate Cloud Run services in `asia-southeast1`. The staff service checks the signed IAP identity and the authorised email list. Cloud SQL for MySQL stores the responses. The [schema and bootstrap code](database/) define the database and grants for submission, staff access and reporting.

Cloud Scheduler triggers the [daily job](jobs/daily.py) at 00:05 in `Asia/Kuala_Lumpur`. It reads the previous business day, stores the raw CSV in a private bucket and writes the daily summary to a second private bucket. Retries reuse the stored snapshot. The job rejects duplicate IDs and invalid ratings.

## Verification without a deployment

Use the [Dataset D instructions](../README.md#d--check-the-scheduled-report) to compare the archived report with the receipts and a local Spark recount. The aggregation unit test can also run in a separate Python 3.12 environment from this directory.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-cloud.lock pytest==9.2.0 httpx2==2.18.1
.venv/bin/python -m pytest -q tests/test_cloud.py::test_daily_integrity
```

The other integration test requires an isolated MySQL instance and test users. The browser smoke test writes synthetic responses and requires a disposable HTTPS test deployment specified by `SURVEY_TEST_ORIGIN`.

## Deployment files

| File | Purpose |
| --- | --- |
| [Dockerfile](Dockerfile) | Compile the React frontend and package the Python runtime |
| [Cloud Build configuration](deployment/cloudbuild.yaml) | Build and publish a tagged image to Artifact Registry |
| [Release script](deployment/release.sh) | Deploy the public service, staff service or reporting job from an image digest |
| [Monitoring dashboard](deployment/monitoring.json) | Inspect request volume, latency, instances, database connections and job outcomes |

The release script assumes provisioned resources, service accounts, IAM bindings, Secret Manager entries and a verified image. The project and host identifiers are parameterised in this copy. Set `GCP_PROJECT_ID` and `GCP_PROJECT_NUMBER`, plus `PUBLIC_HOST` for the survey or `STAFF_HOST` and `STAFF_EMAIL` for the dashboard. Scheduler configuration is separate. Deploying changes cloud resources and may incur charges.
