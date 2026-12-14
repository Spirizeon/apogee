# Apogee

Bot HTTP → Pub/Sub (ordering key = user id) → worker (Vertex + gVisor sandboxes) → Firestore.

Needs `gcloud` logged in, a billed project, and Docker only if you build locally. Default region `asia-south1`.

```bash
gcloud config set project YOUR_PROJECT
export ADMIN_BEARER=$(openssl rand -hex 24)
./scripts/deploy.sh
```

```bash
BOT=$(gcloud run services describe apogee-bot --region=asia-south1 --format='value(status.url)')

curl -X POST "$BOT/admin/plan" \
  -H "Authorization: Bearer $ADMIN_BEARER" \
  -H 'Content-Type: application/json' \
  -d '{"user_id":"u1","plan":"free"}'

curl -X POST "$BOT/v1/jobs" \
  -H "Authorization: Bearer $ADMIN_BEARER" \
  -H 'Content-Type: application/json' \
  -d '{"user_id":"u1","message":"What is 2+2? Use run_code."}'
```

Replies: Firestore `users/{id}/messages`. Discord and waitlist are not wired yet.
