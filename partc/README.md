# Local survey and batch processing

Run these commands from `partc/`. The tested environment used macOS on Apple Silicon, Python 3.12.13, Node.js 24.21.0, JDK 21 and PySpark 4.0.5. The hashed Python lock file targets this platform.

## First run

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements.lock
.venv/bin/python -m pip check
./tools/jdk.sh
source tools/env.sh
(cd web && npm ci && npm run build)
python -m app.db
./tools/serve.sh
```

If JDK 21 is already installed, set `JAVA_HOME` and skip the Apple Silicon installer. Source `tools/env.sh` in each new shell.

## Verify a submission

1. Open the [survey](http://127.0.0.1:8000/survey), submit a rating and copy the response ID.
2. On macOS, run `pbcopy < runtime/staff.key` in a second terminal in this directory. Unlock the [staff dashboard](http://127.0.0.1:8000/admin) and look up the ID.
3. Stop the server with Ctrl+C and run `./tools/serve.sh` again. Select the same business date and look up the saved receipt. The database is `runtime/db/survey.sqlite3`. Request outcomes are recorded in `runtime/logs/requests.jsonl`.
4. Export the daily CSV and save its verification JSON. For a new transfer, upload the CSV to XMDrive and download it into a separate `received/` directory. Preserve the original file for comparison.

The server binds to the loopback interface. Keep the generated staff key private. The [reproduction guide](../README.md#reproduce-the-results) uses the archived files and does not modify the survey database.

## Optional browser tests

After building the frontend, leave port 8126 free. Playwright starts its own service with an isolated database.

```bash
source tools/env.sh
(cd web && npx playwright install chromium webkit && npm test)
```
