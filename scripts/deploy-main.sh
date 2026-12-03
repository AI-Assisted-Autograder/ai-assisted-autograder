#!/usr/bin/env bash
# Update the OCI test server to main and rebuild.
set -euo pipefail
cd ~/ai-assisted-autograder

echo "== before: $(git rev-parse --short HEAD) on $(git rev-parse --abbrev-ref HEAD)"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Tracked files have local changes; refusing to update:"; git status --short; exit 1
fi

# The GitHub repo is private and the server has no credentials, so the commits
# arrive as a bundle copied over by scripts/deploy.sh.
git fetch ~/main.bundle main:refs/remotes/origin/main
git checkout main
git merge --ff-only origin/main
rm ~/main.bundle
echo "== after: $(git rev-parse --short HEAD)"

cd web
echo "== override file in use:"; cat docker-compose.override.yml
docker compose up --build -d

echo "== waiting for /health"
for i in $(seq 1 60); do
  if curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1; then break; fi
  sleep 3
done
curl -fsS http://127.0.0.1:8000/health; echo
echo "== /assignments/new -> $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/assignments/new)"
docker compose ps
