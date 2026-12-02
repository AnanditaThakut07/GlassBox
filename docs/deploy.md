# Deploying the GlassBox website

GlassBox is one container: the website, the JSON API and the audit ledger. The Docker build generates the synthetic
world, trains the risk model and seeds a 14-month decision history, so the running container starts in seconds.

**Memory:** the service holds the whole synthetic world in memory, about 550 MB. Pick a host with **at least 1 GB RAM**
(free tiers capped at 512 MB will restart it).

## Option A: Hugging Face Spaces (free, recommended)

Free Docker Spaces have 16 GB RAM and a public URL like `https://<user>-glassbox.hf.space`.

1. Create an account at huggingface.co and an access token with **write** permission (Settings → Access Tokens).
2. Create a new Space: **SDK = Docker**, template **Blank**, visibility **Public**, name e.g. `glassbox`.
3. From the repository root:

   ```bash
   scripts/deploy_hf.sh <your-hf-username>/glassbox
   ```

   When git asks for a password, paste the access token.
4. The Space builds the image (about 5 minutes) and then serves the site on port 7860.

Re-run the script after each new commit to redeploy. The script only pushes to the Space; GitHub is untouched.

Notes:
- A free Space sleeps after a period without visitors and wakes on the next visit (about a minute).
- The ledger lives inside the container, so decisions made by visitors reset when the Space rebuilds or restarts. That is
  intended for a public demo: every restart begins from the same seeded, verified history.

## Option B: any container host (Cloud Run, Railway, Render Standard, Fly.io, a VM)

```bash
docker build -t glassbox .
docker run -p 7860:7860 glassbox          # http://localhost:7860
```

The container listens on `$PORT` (default 7860), so hosts that inject `PORT` work unchanged. Give it ≥ 1 GB RAM and a
health check on `/health`.

Google Cloud Run, for example:

```bash
gcloud run deploy glassbox --source . --memory 2Gi --cpu 1 --allow-unauthenticated --region asia-south1
```

## Optional: LLM-rewritten explanations

Set `GLASSBOX_LLM=1` and `ANTHROPIC_API_KEY` in the host's secrets, and add `anthropic` to `requirements.txt`. The
rewrite is shown only when the grounding guard accepts it; otherwise the standard explanation is used. Leave this off for
a public demo unless you want visitors to spend your API credit.
