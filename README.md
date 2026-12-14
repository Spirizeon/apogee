# Apogee

Apogee is a cloud-native harness for handling everything in personal life — managing accounts, tracking emails and reminders — from the comfort of the user's chat.

**Alpha** is Discord-only.

![Apogee on Google Cloud](docs/architecture.png)

One GCP bill, one IAM model, per-user isolation. No payments, no Exa.

## Deploy

Needs `gcloud` logged in and a billed project. Default region `asia-south1`.

```bash
gcloud config set project YOUR_PROJECT
export ADMIN_BEARER=$(openssl rand -hex 24)
./scripts/deploy.sh
```

Invite the bot, enable **Message Content Intent**, then DM it, `@mention` it, or use `/ask`.
