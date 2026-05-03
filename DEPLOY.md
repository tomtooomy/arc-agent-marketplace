# Deploying Arc Agent Marketplace to Fly.io

Free-tier, SSL-enabled, auto-sleep deploy to `https://<your-app>.fly.dev`.

## 0. Prerequisites

One-time install of `flyctl` (Fly.io CLI):

```powershell
# Windows (PowerShell)
iwr https://fly.io/install.ps1 -useb | iex
```

```bash
# macOS / Linux
curl -L https://fly.io/install.sh | sh
```

Then:

```bash
flyctl auth signup      # or: flyctl auth login
```

Fly.io free tier includes 3 shared-cpu-1x VMs (256MB/512MB). Credit card required for signup but **not charged** at the free tier.

## 1. Launch the app (first time only)

From the project root:

```bash
flyctl launch --no-deploy --copy-config
```

You will be asked:

- **App name**: pick a unique name (e.g. `arc-agent-you`). This becomes your URL: `https://arc-agent-you.fly.dev`
- **Region**: pick closest to you. `sin` (Singapore) is best for Indonesia; Fly will suggest the nearest by default.
- **Postgres / Redis**: say **No** to both.

`--copy-config` keeps our existing `fly.toml`. `--no-deploy` stops before the first deploy so we can set secrets.

## 2. Set secrets

Secrets are encrypted at rest and injected as env vars at runtime. **Do not commit them**.

```bash
# LLM provider key (required for real reasoning). Swap in whichever you use.
flyctl secrets set LLM_API_KEY="sk-xxxxxxxxxxxxxxxxx"

# (Optional, only if you want users clicking Run Demo to burn real USDC — usually NO)
# flyctl secrets set CLIENT_PRIVATE_KEY="0x..."
# flyctl secrets set WORKER_PRIVATE_KEY="0x..."
# flyctl secrets set REVIEWER_PRIVATE_KEY="0x..."
```

The private keys are **not needed** for the public demo because `fly.toml` sets `USE_REAL_CHAIN=false` — the UI runs the demo on an in-memory chain while the agent roster / job feed still read live onchain data from Arc Testnet.

If you later want the live site to trigger real Arc Testnet transactions, set `USE_REAL_CHAIN=true` via `flyctl secrets set USE_REAL_CHAIN=true` and add the private keys above.

## 3. Deploy

```bash
flyctl deploy
```

This builds the Docker image remotely (no local Docker required), runs the health check at `/api/config`, then routes traffic.

Expected output ends with:

```
Visit your newly deployed app at https://<app>.fly.dev/
```

## 4. Open it

```bash
flyctl open
```

or navigate to the `.fly.dev` URL manually.

## 5. Verify

- Hero shows **"● Live on Arc Testnet · chain 5042002"**
- Stats strip shows the real number of agents / jobs / settled / USDC volume
- Agent Roster shows your 3 registered agents with explorer links
- Job Feed shows the settled demo job from Arc Testnet
- Clicking **▶ Run demo** (with default mock checkbox unchecked) runs a fresh
  LLM-driven agent workflow on MockChain in ~10 seconds

## Useful commands

```bash
flyctl status              # current health
flyctl logs                # tail runtime logs
flyctl secrets list        # see which secrets are set (values hidden)
flyctl scale count 0       # stop the app (saves resources)
flyctl scale count 1       # start it again
flyctl apps destroy <app>  # delete completely
```

## Troubleshooting

**Build fails with "solcx" / compile errors**
`py-solc-x` is only needed for `scripts/deploy.py`, never at runtime. If it
breaks the image build, you can remove it from `requirements.txt` before
deploying.

**Health check failing at `/api/config`**
Check `flyctl logs`. Most common cause: missing `LLM_API_KEY` when `LLM_MOCK=false`. Either set the secret or set `LLM_MOCK=true` temporarily:

```bash
flyctl secrets set LLM_MOCK=true
```

**App sleeping too aggressively**
Free tier sleeps after ~5 minutes idle. First request wakes it (~3s cold start). To keep 1 machine always warm (costs ~$1.94/month):

```toml
# in fly.toml
[http_service]
  auto_stop_machines   = "off"
  min_machines_running = 1
```
