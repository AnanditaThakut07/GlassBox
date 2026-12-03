# Deploying the GlassBox website

GlassBox has two parts:

| Part | What it is | Recommended host |
|---|---|---|
| **Engine + API** | FastAPI service, risk model, learning state and the hash-chained audit ledger (one Docker container) | **Render** (free web service) |
| **Website** | static HTML/JS/CSS in `glassbox/web/`, no build step | **Vercel** (free static hosting) |

The website only talks to the API over HTTPS, so it can live on a different domain. The API also serves the same website
itself at `/`, so the Render URL alone is a complete demo; Vercel adds a fast, always-on front door.

The Docker build generates the synthetic world, trains the risk model and seeds a 14-month decision history, so the
container starts in seconds. **Memory:** about 330 MB at rest (only the live 18-month stream is loaded, and SHAP values come
straight from LightGBM), which fits Render's free 512 MB.

## 1. Engine + API on Render

1. Sign in at render.com with the GitHub account that owns the repository.
2. **New → Blueprint**, pick the `GlassBox` repository. Render reads [`render.yaml`](../render.yaml) and creates the
   `glassbox-api` web service (Docker, free plan, health check `/health`).
3. The first build takes about 5 minutes (it builds the world, trains and seeds). When it is live, open
   `https://glassbox-api-XXXX.onrender.com`: that URL is already the full website.

Free-plan behaviour, stated plainly:
- The service **sleeps after ~15 minutes without traffic** and takes up to a minute to wake. The website shows a
  "waking up the decision engine" screen and retries on its own. Open the site a few minutes before a live demo.
- There is no persistent disk on the free plan: decisions made by visitors reset on every redeploy or restart, back to
  the same seeded, verified history. For a public demo that is a feature (every visitor starts from a clean chain).
  For persistence, use a paid instance with a disk mounted at `/app/artifacts/site`.

To lock the API to your website only, set `GLASSBOX_CORS_ORIGINS` (comma-separated) to the Vercel URL, e.g.
`https://glassbox.vercel.app`. The default `*` is fine: the API uses no cookies or credentials.

## 2. Website on Vercel

1. Sign in at vercel.com with GitHub, **Add New → Project**, import the `GlassBox` repository.
2. Leave **Root Directory** as `./` and **Framework Preset** as *Other*. Vercel picks up [`vercel.json`](../vercel.json),
   which publishes `glassbox/web` (no install step, no server code).
3. Under **Environment Variables** add `GLASSBOX_API_URL` = your Render URL (no trailing slash), e.g.
   `https://glassbox-api-XXXX.onrender.com`.
4. Deploy. The build step only writes `static/config.js` with that URL; every page then calls the Render API.

Both services redeploy automatically on every push to `main`.

Check it: open the Vercel URL, then the **Audit trail** page → *Verify chain*. The browser's network tab should show the
requests going to the Render domain.

## Local equivalent

```bash
make api                                     # API + site on http://localhost:8000
cd glassbox/web && python3 -m http.server 5500   # static site alone; set static/config.js to http://localhost:8000
```

## Alternatives

### Hugging Face Spaces (free, 16 GB RAM)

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

### Any container host (Cloud Run, Railway, Fly.io, a VM)

```bash
docker build -t glassbox .
docker run -p 7860:7860 glassbox          # http://localhost:7860
```

The container listens on `$PORT` (default 7860), so hosts that inject `PORT` work unchanged. Give it ≥ 512 MB RAM and a
health check on `/health`.

Google Cloud Run, for example:

```bash
gcloud run deploy glassbox --source . --memory 2Gi --cpu 1 --allow-unauthenticated --region asia-south1
```

## Optional: LLM-rewritten explanations

Set `GLASSBOX_LLM=1` and `ANTHROPIC_API_KEY` in the host's secrets, and add `anthropic` to `requirements.txt`.
`GLASSBOX_LLM_MODEL` picks the model (default `claude-opus-5-5`); if the call fails for any reason the standard
explanation is shown and the response says so. The
rewrite is shown only when the grounding guard accepts it; otherwise the standard explanation is used. Leave this off for
a public demo unless you want visitors to spend your API credit.
