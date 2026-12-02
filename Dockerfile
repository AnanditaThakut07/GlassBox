# GlassBox: website + API in one container.
# The image builds the synthetic world, trains the risk model and seeds the live ledger at build time,
# so the container starts serving in seconds. Listens on $PORT (default 7860, Hugging Face Spaces).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PORT=7860
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 make \
    && rm -rf /var/lib/apt/lists/*

# run as an unprivileged user (uid 1000 is what Hugging Face Spaces expects)
RUN useradd -m -u 1000 glassbox
WORKDIR /app

COPY requirements.txt pyproject.toml ./
RUN pip install -r requirements.txt

COPY --chown=glassbox:glassbox . .
RUN pip install --no-deps -e . && chown -R glassbox:glassbox /app
USER glassbox

# deterministic: same seeds -> same world, same model fingerprint, same demo history
RUN python -m glassbox.world.generator \
    && python -m glassbox.model.train \
    && python -m glassbox.api.seed

EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"7860\")}/health')"
CMD ["sh", "-c", "uvicorn glassbox.api.main:app --host 0.0.0.0 --port ${PORT:-7860} --workers 1"]
