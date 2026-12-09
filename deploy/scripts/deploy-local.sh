#!/usr/bin/env bash
# Real Kubernetes deployment to Minikube WITHOUT GitHub, a registry or Argo CD:
# builds both images with Docker, loads them into Minikube and applies
# deploy/k8s/overlays/local.
source "$(dirname "$0")/common.sh"
need docker "Install Docker Desktop and start it."
need minikube "Install it: https://minikube.sigs.k8s.io/docs/start/"
require_cluster
docker info >/dev/null 2>&1 || die "Docker is not running. Open Docker Desktop and wait for 'Engine running'."

sha=$(git -C "$ROOT_DIR" rev-parse HEAD 2>/dev/null || echo local)
for component in backend frontend; do
  image="pipeline-dashboard-$component:local"
  info "docker build -t $image $component/"
  docker build -t "$image" --build-arg "GIT_SHA=$sha" "$ROOT_DIR/$component"
  info "Loading $image into Minikube"
  minikube image load --overwrite=true "$image"
  minikube image ls > "${TMPDIR:-/tmp}/minikube-images.txt"
  grep -q "pipeline-dashboard-$component:local" "${TMPDIR:-/tmp}/minikube-images.txt" \
    || die "$image is not in Minikube after loading. Run: minikube image load $image"
done

info "Creating the namespace and Secret"
"$(dirname "$0")/k8s-secrets.sh"

# Jobs are immutable once created; re-running the deploy re-runs migrations.
kubectl -n "$NAMESPACE" delete job db-migrate smoke-test --ignore-not-found >/dev/null
info "Applying deploy/k8s/overlays/local"
kubectl apply -k "$ROOT_DIR/deploy/k8s/overlays/local"
# Restart so pods pick up images rebuilt under the same tag.
kubectl -n "$NAMESPACE" rollout restart deployment/backend-api deployment/backend-worker deployment/frontend >/dev/null

info "Waiting for the rollout"
kubectl -n "$NAMESPACE" rollout status statefulset/postgres --timeout=180s
kubectl -n "$NAMESPACE" wait --for=condition=complete job/db-migrate --timeout=300s
for d in backend-api backend-worker frontend; do
  kubectl -n "$NAMESPACE" rollout status "deployment/$d" --timeout=300s
done
info "Deployed. Open the dashboard with:"
echo "    minikube service frontend -n $NAMESPACE"
echo "or  kubectl -n $NAMESPACE port-forward svc/frontend 8081:80   ->  http://localhost:8081"
