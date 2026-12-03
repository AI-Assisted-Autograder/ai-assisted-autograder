#!/usr/bin/env bash
# Run locally from the repo root: bundles local main, copies it to the server, runs deploy_main.sh there.
set -euo pipefail
KEY=~/.ssh/oci_autograder
HOST=ubuntu@129.159.191.169
BUNDLE="$(mktemp -d)/main.bundle"
git bundle create "$BUNDLE" main
scp -i "$KEY" "$BUNDLE" "$HOST:main.bundle"
ssh -i "$KEY" "$HOST" 'bash -s' < scripts/deploy-main.sh
