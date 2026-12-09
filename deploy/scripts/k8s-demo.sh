#!/usr/bin/env bash
# Docker + Kubernetes demo: build the pipeline's backend image with Docker,
# run it as pods on Kubernetes and write a proof report (JSON + HTML).
#
#   deploy/scripts/k8s-demo.sh up          # build, load, deploy, prove  (default)
#   deploy/scripts/k8s-demo.sh up --heal   # ...and run the self-healing test
#   deploy/scripts/k8s-demo.sh heal        # delete a pod, time its replacement
#   deploy/scripts/k8s-demo.sh proof       # re-collect the report
#   deploy/scripts/k8s-demo.sh open        # live JSON at http://localhost:8090
#   deploy/scripts/k8s-demo.sh down        # remove the demo
#
# Works with Minikube (started for you if needed), kind or Docker Desktop's
# Kubernetes. Output: demo-output/k8s-proof.json and demo-output/k8s-proof.html
source "$(dirname "$0")/common.sh"

PYTHON=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then PYTHON=$candidate; break; fi
done
[[ -n "$PYTHON" ]] || die "Python 3 is required."
need docker "Install Docker Desktop: https://www.docker.com/products/docker-desktop/"
need kubectl "Install it: https://kubernetes.io/docs/tasks/tools/ (macOS: brew install kubectl)"

exec "$PYTHON" "$(dirname "$0")/k8s_demo.py" "$@"
