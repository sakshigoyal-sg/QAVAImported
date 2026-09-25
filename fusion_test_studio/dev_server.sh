#!/bin/sh
# Dev-only launcher: fixed DB path (so this session's seed scripts and the
# server share state) + example.com allowed for local playback verification.
export FUSION_STUDIO_DB="/tmp/fusion-test-studio-dev.db"
export FUSION_STUDIO_ALLOWED_HOSTS="example.com"
# Local dev key so the Studio UI keeps working without a hidden auth bypass
# baked into source -- a real deployment sets its own FUSION_STUDIO_API_KEYS
# (key:role:actor_name[,...]) and never uses this value. See auth.py.
export FUSION_STUDIO_API_KEYS="${FUSION_STUDIO_API_KEYS:-dev-local-key:admin:dev-user}"
exec .venv/bin/uvicorn fusion_test_studio.api:app --port 8090
