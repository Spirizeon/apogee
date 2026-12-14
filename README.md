
<div align="center">

# Apogee

### **Let your agent do everything for you, just text it like your crush**

**Cloud-native harness for personal life.**  
Accounts, research, forms, code, reminders, and web tasks

![Alpha](https://img.shields.io/badge/status-alpha-orange)
![Discord](https://img.shields.io/badge/interface-Discord-5865F2)
![Google Cloud](https://img.shields.io/badge/cloud-Google%20Cloud-4285F4)
![Python](https://img.shields.io/badge/python-3.12+-blue)
![Gemini](https://img.shields.io/badge/model-Gemini-8E75B2)









  
## How does it work? 





  


<img width="1000" alt="2026_12_14_19_00_43_screenshot" src="https://github.com/user-attachments/assets/000658e0-bebd-4a77-8f49-7efd9a95bb1c" />


</div>

<div align="justify">
  
Apogee is a serverless Google Cloud system that turns Discord messages into real-world actions via a Gemini agent. The always-on bot service (FastAPI + discord.py) listens for DMs, mentions, or `/ask` commands, packages each request as a `JobMessage`, and publishes it to an ordered Pub/Sub topic. 

A scale-to-zero worker service receives the push, enforces the user’s daily caps (messages, tool calls, search queries) via transactional Firestore updates, then runs a multi-round agent loop with Gemini. In that loop the model can call three tools: a real headless Chromium browser (Playwright) that can navigate, click, type, and screenshot; a network-free Python sandbox (gVisor) for code execution; and a simple page-text fetcher. 

Results and the latest screenshot are written back to Firestore and posted into the original Discord channel, while conversation history, job status, and usage remain persisted for the next turn.
Everything runs serverless on Google Cloud. The bot stays warm; workers scale to zero.

**Alpha is Discord-only.**

</div>



## Features

| Capability | Details |
|------------|---------|
| **Real browser control** | Full Chromium session per job — navigate, snapshot DOM, click, type, press keys, screenshot |
| **Code execution** | Python 3 in a locked-down sandbox (no network) |
| **Chat-native** | DM the bot, `@mention` it, or use `/ask` |
| **Memory** | Conversation history, job tracking, and usage stored in Firestore |
| **Plans & caps** | Free / Pro tiers with daily limits on messages, tool calls, and search queries |
| **Cloud-native** | Cloud Run + Pub/Sub + Firestore + Secret Manager + Vertex AI |
| **Observability** | Job status, tool call logs, screenshots returned to Discord |

---

## Quick Start

### Prerequisites
- Google Cloud project with billing enabled
- `gcloud` CLI authenticated
- Discord bot token (Message Content Intent enabled)

### Deploy

```bash
gcloud config set project YOUR_PROJECT
export ADMIN_BEARER=$(openssl rand -hex 24)
export DISCORD_BOT_TOKEN=your-bot-token

./scripts/deploy.sh
```

The script:
1. Enables required APIs
2. Creates Artifact Registry, Firestore, secrets, and service accounts
3. Builds and deploys both services via Cloud Build
4. Wires Pub/Sub push subscription to the worker

After deploy, invite the bot and start talking to it.





## Tech Stack

- **Language**: Python 3.12+
- **Bot**: FastAPI + discord.py
- **Worker**: FastAPI + google-genai + Playwright
- **Data**: Firestore
- **Queue**: Cloud Pub/Sub (ordered, with DLQ)
- **Compute**: Cloud Run (gen1 bot, gen2 worker)
- **AI**: Vertex AI / Gemini (with escalation model)
- **Sandbox**: gVisor (optional local fallback for dev)
- **CI/CD**: Cloud Build + Artifact Registry

---

## Development

```bash
# Run tests
make test

# Local sandbox flag (dev only)
export APOGEE_ALLOW_LOCAL_SANDBOX=1
```

---

## Roadmap

- [ ] More chat surfaces (Telegram, Slack, iMessage, etc.)
- [ ] Persistent browser sessions / logged-in accounts
- [ ] Email & calendar connectors
- [ ] Scheduled / recurring jobs
- [ ] Better multimodal replies
- [ ] Self-hostable option

