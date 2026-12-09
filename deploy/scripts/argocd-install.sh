#!/usr/bin/env bash
# Install Argo CD into Minikube and register the GitOps application.
#   deploy/scripts/argocd-install.sh [https://github.com/<owner>/<repo>.git]
# Without an argument the repo URL comes from `git remote get-url origin`.
# The repository must be pushed to GitHub (public, or add credentials in Argo CD).
#
# ARGOCD_PATH picks the overlay Argo CD syncs (default deploy/k8s/overlays/minikube,
# which needs CI to publish images). Without a registry, sync the images you built
# and loaded into Minikube with deploy-local.sh:
#   ARGOCD_PATH=deploy/k8s/overlays/local deploy/scripts/argocd-install.sh
source "$(dirname "$0")/common.sh"
require_cluster

ARGOCD_PATH=${ARGOCD_PATH:-deploy/k8s/overlays/minikube}
[[ "$ARGOCD_PATH" =~ ^deploy/k8s/overlays/[a-z0-9-]+$ && -d "$ROOT_DIR/$ARGOCD_PATH" ]] \
  || die "ARGOCD_PATH must be an overlay folder such as deploy/k8s/overlays/local"

repo_url=${1:-$(git -C "$ROOT_DIR" remote get-url origin 2>/dev/null || true)}
[[ -n "$repo_url" ]] || die "Pass the repository URL: $0 https://github.com/<owner>/<repo>.git"
# git@github.com:owner/repo.git -> https://github.com/owner/repo.git
if [[ "$repo_url" == git@github.com:* ]]; then repo_url="https://github.com/${repo_url#git@github.com:}"; fi
[[ "$repo_url" == *.git ]] || repo_url="$repo_url.git"
info "GitOps source: $repo_url"

info "Installing Argo CD $ARGOCD_VERSION"
kubectl get namespace argocd >/dev/null 2>&1 || kubectl create namespace argocd >/dev/null
kubectl apply -n argocd --server-side --force-conflicts \
  -f "https://raw.githubusercontent.com/argoproj/argo-cd/${ARGOCD_VERSION}/manifests/install.yaml" >/dev/null
kubectl apply --server-side --force-conflicts -f "$ROOT_DIR/deploy/argocd/argocd-cm-patch.yaml" >/dev/null
kubectl apply --server-side --force-conflicts -f "$ROOT_DIR/deploy/argocd/notifications-cm.yaml" >/dev/null

token=$(env_value ARGOCD_WEBHOOK_TOKEN)
if [[ -z "$token" ]]; then
  warn "ARGOCD_WEBHOOK_TOKEN is empty in .env: Argo CD will not push notifications (polling still works)."
else
  kubectl -n argocd create secret generic argocd-notifications-secret \
    --from-literal=dashboard-token="$token" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
fi

info "Waiting for Argo CD to start"
kubectl -n argocd rollout status deployment/argocd-server --timeout=300s
kubectl -n argocd rollout status deployment/argocd-repo-server --timeout=300s
kubectl -n argocd rollout status statefulset/argocd-application-controller --timeout=300s
kubectl -n argocd rollout restart deployment/argocd-notifications-controller >/dev/null 2>&1 || true

"$(dirname "$0")/k8s-secrets.sh"
kubectl apply -f "$ROOT_DIR/deploy/argocd/worker-rbac.yaml" >/dev/null 2>&1 || {
  kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  kubectl apply -f "$ROOT_DIR/deploy/argocd/worker-rbac.yaml" >/dev/null
}

info "Registering the application"
for f in project.yaml application.yaml; do
  sed -E -e "s#https://github.com/[^/ ]+/[^/ ]+\.git#${repo_url}#" \
         -e "s#path: deploy/k8s/overlays/minikube#path: ${ARGOCD_PATH}#" \
    "$ROOT_DIR/deploy/argocd/$f" | kubectl apply -f - >/dev/null
done

password=$(kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' 2>/dev/null | base64 --decode || true)
info "Argo CD is syncing $ARGOCD_PATH from $repo_url"
echo "    UI:       kubectl -n argocd port-forward svc/argocd-server 8443:443   ->  https://localhost:8443"
echo "    Login:    admin / ${password:-<see argocd-initial-admin-secret>}"
echo "    Status:   kubectl -n argocd get application pipeline-dashboard"
echo "    Dashboard (after sync): minikube service frontend -n $NAMESPACE"
