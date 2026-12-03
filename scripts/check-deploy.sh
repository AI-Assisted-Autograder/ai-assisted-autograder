#!/usr/bin/env bash
# Read-only. Run from the repo root:
#   ssh -i ~/.ssh/oci_autograder ubuntu@129.159.191.169 'bash -s' < scripts/check-deploy.sh
cd ~/ai-assisted-autograder/web || exit 1
echo "== commit: $(git rev-parse --short HEAD)"
echo "== uptime / memory"; uptime; free -m
echo "== disk"; df -h / | tail -1
echo "== containers"; docker compose ps -a </dev/null
echo "== container state"; docker inspect web-web-1 --format 'status={{.State.Status}} restarts={{.RestartCount}} exit={{.State.ExitCode}} oom={{.State.OOMKilled}}' </dev/null
echo "== local /health -> $(curl -s -m 10 -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/health)"
echo "== web logs (last 40 lines)"; docker compose logs --no-color --tail 40 web </dev/null
echo "== out-of-memory kills"; sudo -n dmesg 2>/dev/null | grep -i -E 'out of memory|oom-kill' | tail -5
