#!/bin/bash
# Redeploy one service or the job from an immutable, previously built image.
set -euo pipefail
project="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID}"
region=asia-southeast1
number="${GCP_PROJECT_NUMBER:?Set GCP_PROJECT_NUMBER}"
sql="$project:$region:survey-db"
digest=${2:?Pass a Cloud Build image digest}
[[ "$digest" =~ ^sha256:[a-f0-9]{64}$ ]] || exit 2
image="$region-docker.pkg.dev/$project/survey/app@$digest"
common=(--project="$project" --region="$region" --image="$image" --cpu=1 --memory=512Mi --set-cloudsql-instances="$sql")
case "$1" in
  report)
    exec gcloud run jobs deploy survey-daily "${common[@]}" --tasks=1 --max-retries=1 --task-timeout=180s \
      --service-account="survey-report@$project.iam.gserviceaccount.com" \
      --command=python --args=-m,jobs.daily --set-secrets=DB_PASSWORD=survey-job:1 \
      --set-env-vars="DB_USER=survey_job,DB_SOCKET=/cloudsql/$sql,RAW_BUCKET=$project-raw,SUMMARY_BUCKET=$project-summary"
    ;;
  public)
    name=company-a-survey
    custom_host="${PUBLIC_HOST:?Set PUBLIC_HOST}"
    user=api
    flags=(--allow-unauthenticated)
    ;;
  staff)
    name=company-a-staff
    custom_host="${STAFF_HOST:?Set STAFF_HOST}"
    user=staff
    flags=(--no-allow-unauthenticated --iap)
    ;;
  *) exit 2 ;;
esac
host="$name-$number.$region.run.app,$custom_host"
# Use a separate gcloud delimiter to preserve the comma in SERVICE_HOSTS.
env="^|^SERVICE_ROLE=$1|SERVICE_HOSTS=$host|DB_USER=survey_$user|DB_SOCKET=/cloudsql/$sql"
if [[ "$1" == staff ]]; then
    env="$env|IAP_AUDIENCE=/projects/$number/locations/$region/services/$name|STAFF_EMAILS=${STAFF_EMAIL:?Specify the approved dashboard user}"
fi
exec gcloud run deploy "$name" "${common[@]}" "${flags[@]}" --execution-environment=gen2 \
  --service-account="survey-$1@$project.iam.gserviceaccount.com" --set-env-vars="$env" \
  --set-secrets="DB_PASSWORD=survey-$user:1" --min=0 --max=2 --concurrency=40 --timeout=30s --port=8080
