#!/bin/sh
# Dev-only launcher: fixed DB path (so this session's seed scripts and the
# server share state) + example.com allowed for local playback verification.
export FUSION_STUDIO_DB="/tmp/fusion-test-studio-dev.db"
export FUSION_STUDIO_ALLOWED_HOSTS="example.com"
exec .venv/bin/uvicorn fusion_test_studio.api:app --port 8090
