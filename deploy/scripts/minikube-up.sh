#!/usr/bin/env bash
# Start (or reuse) a Minikube cluster sized for the dashboard plus Argo CD.
#   WITH_CALICO=1 deploy/scripts/minikube-up.sh   # enforce NetworkPolicies
source "$(dirname "$0")/common.sh"

need minikube "Install it: https://minikube.sigs.k8s.io/docs/start/"
need kubectl "Install it: https://kubernetes.io/docs/tasks/tools/"

if minikube status >/dev/null 2>&1; then
  info "Minikube is already running"
else
  args=(start --cpus="${MINIKUBE_CPUS:-4}" --memory="${MINIKUBE_MEMORY:-6g}" --driver="${MINIKUBE_DRIVER:-docker}")
  [[ "${WITH_CALICO:-0}" == "1" ]] && args+=(--cni=calico)
  info "minikube ${args[*]}"
  minikube "${args[@]}"
fi
info "Enabling metrics-server (needed by the HorizontalPodAutoscaler)"
minikube addons enable metrics-server >/dev/null
kubectl get nodes
info "Cluster ready. Next: deploy/scripts/deploy-local.sh (no GitHub needed) or deploy/scripts/argocd-install.sh (GitOps)."
