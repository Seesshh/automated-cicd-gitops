#!/usr/bin/env bash
# Remove the application (and optionally Argo CD) from the cluster.
#   deploy/scripts/teardown.sh [--argocd]
source "$(dirname "$0")/common.sh"
require_cluster
kubectl -n argocd delete application pipeline-dashboard --ignore-not-found 2>/dev/null || true
kubectl delete namespace "$NAMESPACE" --ignore-not-found
kubectl delete namespace pipeline-demo --ignore-not-found   # deploy/scripts/k8s-demo.sh
if [[ "${1:-}" == "--argocd" ]]; then
  kubectl delete namespace argocd --ignore-not-found
fi
info "Removed. 'minikube delete' removes the whole cluster."
