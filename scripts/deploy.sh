#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
PROJECT_ID="${PROJECT_ID:?set PROJECT_ID or gcloud config set project}"
REGION="${REGION:-asia-south1}"
ADMIN_BEARER="${ADMIN_BEARER:?set ADMIN_BEARER}"
DISCORD_BOT_TOKEN="${DISCORD_BOT_TOKEN:-unset}"

AR="${REGION}-docker.pkg.dev/${PROJECT_ID}/apogee"
BOT_SA="apogee-bot@${PROJECT_ID}.iam.gserviceaccount.com"
WORKER_SA="apogee-worker@${PROJECT_ID}.iam.gserviceaccount.com"
PUSHER_SA="apogee-pubsub-pusher@${PROJECT_ID}.iam.gserviceaccount.com"

echo "project=${PROJECT_ID} region=${REGION}"
gcloud config set project "${PROJECT_ID}" >/dev/null
PROJECT_NUMBER="$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')"

gcloud services enable \
  run.googleapis.com \
  pubsub.googleapis.com \
  firestore.googleapis.com \
  secretmanager.googleapis.com \
  artifactregistry.googleapis.com \
  aiplatform.googleapis.com \
  cloudbuild.googleapis.com \
  logging.googleapis.com \
  iamcredentials.googleapis.com

gcloud artifacts repositories create apogee \
  --repository-format=docker --location="${REGION}" --quiet 2>/dev/null || true

gcloud firestore databases create --location="${REGION}" --type=firestore-native --quiet 2>/dev/null || true

ensure_secret() {
  local name="$1" value="$2"
  if gcloud secrets describe "${name}" >/dev/null 2>&1; then
    printf '%s' "${value}" | gcloud secrets versions add "${name}" --data-file=-
  else
    printf '%s' "${value}" | gcloud secrets create "${name}" --data-file=-
  fi
}
ensure_secret admin-bearer "${ADMIN_BEARER}"
ensure_secret discord-bot-token "${DISCORD_BOT_TOKEN}"

for sa in apogee-bot apogee-worker apogee-pubsub-pusher; do
  gcloud iam service-accounts create "${sa}" --quiet 2>/dev/null || true
done

gcloud projects add-iam-policy-binding "${PROJECT_ID}" --member="serviceAccount:${BOT_SA}" --role=roles/datastore.user --quiet >/dev/null
gcloud projects add-iam-policy-binding "${PROJECT_ID}" --member="serviceAccount:${WORKER_SA}" --role=roles/datastore.user --quiet >/dev/null
gcloud projects add-iam-policy-binding "${PROJECT_ID}" --member="serviceAccount:${WORKER_SA}" --role=roles/aiplatform.user --quiet >/dev/null

for sa in "${BOT_SA}" "${WORKER_SA}"; do
  gcloud secrets add-iam-policy-binding admin-bearer --member="serviceAccount:${sa}" --role=roles/secretmanager.secretAccessor --quiet >/dev/null
  gcloud secrets add-iam-policy-binding discord-bot-token --member="serviceAccount:${sa}" --role=roles/secretmanager.secretAccessor --quiet >/dev/null
done

gcloud pubsub topics create apogee-jobs --quiet 2>/dev/null || true
gcloud pubsub topics create apogee-jobs-dlq --quiet 2>/dev/null || true
gcloud pubsub topics add-iam-policy-binding apogee-jobs \
  --member="serviceAccount:${BOT_SA}" --role=roles/pubsub.publisher --quiet >/dev/null
gcloud pubsub topics add-iam-policy-binding apogee-jobs-dlq \
  --member="serviceAccount:service-${PROJECT_NUMBER}@gcp-sa-pubsub.iam.gserviceaccount.com" \
  --role=roles/pubsub.publisher --quiet >/dev/null

gcloud iam service-accounts add-iam-policy-binding "${PUSHER_SA}" \
  --member="serviceAccount:service-${PROJECT_NUMBER}@gcp-sa-pubsub.iam.gserviceaccount.com" \
  --role=roles/iam.serviceAccountTokenCreator --quiet >/dev/null

gcloud artifacts repositories add-iam-policy-binding apogee \
  --location="${REGION}" \
  --member="serviceAccount:${PROJECT_NUMBER}@cloudbuild.gserviceaccount.com" \
  --role=roles/artifactregistry.writer --quiet >/dev/null

gcloud builds submit --config cloudbuild.yaml --substitutions="_AR=${AR},_TAG=latest"

gcloud run deploy apogee-bot \
  --image="${AR}/bot:latest" \
  --region="${REGION}" \
  --service-account="${BOT_SA}" \
  --cpu=1 --memory=512Mi \
  --min-instances=1 --max-instances=1 \
  --no-cpu-throttling \
  --execution-environment=gen1 \
  --allow-unauthenticated \
  --set-env-vars="GCP_PROJECT=${PROJECT_ID},GCP_REGION=${REGION},PUBSUB_TOPIC=apogee-jobs" \
  --set-secrets="ADMIN_BEARER=admin-bearer:latest,DISCORD_BOT_TOKEN=discord-bot-token:latest" \
  --quiet

WORKER_FLAGS=(
  --image="${AR}/worker:latest"
  --region="${REGION}"
  --service-account="${WORKER_SA}"
  --cpu=2 --memory=4Gi
  --concurrency=1 --min-instances=0 --max-instances=5
  --timeout=900
  --execution-environment=gen2
  --no-allow-unauthenticated
  --cpu-boost
  --set-env-vars="GCP_PROJECT=${PROJECT_ID},GCP_REGION=${REGION},VERTEX_LOCATION=global,VERTEX_MODEL=gemini-3.8-flash,VERTEX_ESCALATE_MODEL=gemini-3.8-flash"
  --set-secrets="ADMIN_BEARER=admin-bearer:latest,DISCORD_BOT_TOKEN=discord-bot-token:latest,GEMINI_API_KEY=gemini-api-key:latest"
  --quiet
)
if ! gcloud beta run deploy apogee-worker "${WORKER_FLAGS[@]}" --sandbox-launcher; then
  echo "sandbox-launcher flag not available; deploying without it"
  gcloud run deploy apogee-worker "${WORKER_FLAGS[@]}"
fi

WORKER_URL="$(gcloud run services describe apogee-worker --region="${REGION}" --format='value(status.url)')"
gcloud run services add-iam-policy-binding apogee-worker \
  --region="${REGION}" \
  --member="serviceAccount:${PUSHER_SA}" \
  --role=roles/run.invoker --quiet >/dev/null

if gcloud pubsub subscriptions describe apogee-jobs-worker >/dev/null 2>&1; then
  gcloud pubsub subscriptions update apogee-jobs-worker \
    --push-endpoint="${WORKER_URL}/pubsub" \
    --push-auth-service-account="${PUSHER_SA}" --quiet
else
  gcloud pubsub subscriptions create apogee-jobs-worker \
    --topic=apogee-jobs \
    --ack-deadline=600 \
    --enable-message-ordering \
    --push-endpoint="${WORKER_URL}/pubsub" \
    --push-auth-service-account="${PUSHER_SA}" \
    --dead-letter-topic=apogee-jobs-dlq \
    --max-delivery-attempts=5
fi

BOT_URL="$(gcloud run services describe apogee-bot --region="${REGION}" --format='value(status.url)')"
echo
echo "bot ${BOT_URL}"
echo "curl -X POST ${BOT_URL}/admin/plan -H 'Authorization: Bearer \$ADMIN_BEARER' -H 'Content-Type: application/json' -d '{\"user_id\":\"u1\",\"plan\":\"free\"}'"
echo "curl -X POST ${BOT_URL}/v1/jobs -H 'Authorization: Bearer \$ADMIN_BEARER' -H 'Content-Type: application/json' -d '{\"user_id\":\"u1\",\"message\":\"hello\"}'"
