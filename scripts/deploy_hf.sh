#!/usr/bin/env bash
# Deploy the committed HEAD to a Hugging Face Space (Docker SDK).
#
#   scripts/deploy_hf.sh <hf-username>/<space-name>
#
# Builds a clean snapshot of HEAD, adds the Space metadata header that Hugging Face needs at the top of
# README.md, and pushes it to the Space repository. Your GitHub repository is not touched.
# Git will ask for your Hugging Face username and an access token with write permission.
set -euo pipefail
SPACE="${1:?usage: scripts/deploy_hf.sh <hf-username>/<space-name>}"
REPO_DIR="$(git rev-parse --show-toplevel)"
REV="$(git -C "$REPO_DIR" rev-parse --short HEAD)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

git -C "$REPO_DIR" archive HEAD | tar -x -C "$TMP"
cd "$TMP"
{
  printf -- '---\ntitle: GlassBox\nemoji: 🔎\ncolorFrom: blue\ncolorTo: gray\nsdk: docker\napp_port: 7860\npinned: false\nshort_description: Self-auditing AI decision engine for loan underwriting\n---\n\n'
  cat README.md
} > README.space.md && mv README.space.md README.md

git init -q -b main
git add -A
git -c user.name="$(git -C "$REPO_DIR" config user.name)" -c user.email="$(git -C "$REPO_DIR" config user.email)" \
  commit -q -m "Deploy GlassBox ${REV}"
# the Space is a deploy target that always mirrors one snapshot, so its history is replaced
git push --force "https://huggingface.co/spaces/${SPACE}" main
echo "Pushed ${REV}. The Space builds in ~5 minutes: https://huggingface.co/spaces/${SPACE}"
