<div align="center">

# apogee

### Cloud-native harness for personal life, from chat

Managing accounts, tracking emails and reminders — from the comfort of the user's chat.

Alpha is Discord-only.

</div>

---

<img width="1907" alt="Apogee on Google Cloud" src="docs/architecture.png" />

## Deploy

Needs `gcloud` logged in and a billed project. Default region `asia-south1`.

```bash
gcloud config set project YOUR_PROJECT
export ADMIN_BEARER=$(openssl rand -hex 24)
./scripts/deploy.sh
```

Invite the bot, enable **Message Content Intent**, then DM it, `@mention` it, or use `/ask`.
