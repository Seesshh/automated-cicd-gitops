#!/usr/bin/env bash
# Point the GitOps overlay and the Argo CD files at your GitHub account.
#   deploy/scripts/configure-gitops.sh <github-owner> [repo-name] [ghcr|dockerhub:<namespace>]
# Commit and push the result; CI keeps the image tags current afterwards.
source "$(dirname "$0")/common.sh"

owner=${1:-}; repo=${2:-automated-cicd-gitops}; registry=${3:-ghcr}
[[ -n "$owner" ]] || die "usage: $0 <github-owner> [repo-name] [ghcr|dockerhub:<namespace>]"
owner_lc=$(echo "$owner" | tr '[:upper:]' '[:lower:]')

case "$registry" in
  ghcr) image_prefix="ghcr.io/$owner_lc" ;;
  dockerhub:*) image_prefix="docker.io/${registry#dockerhub:}" ;;
  *) die "registry must be ghcr or dockerhub:<namespace>" ;;
esac

overlay="$ROOT_DIR/deploy/k8s/overlays/minikube/kustomization.yaml"
sed -i.bak -E "s#newName: .*/pipeline-dashboard-(backend|frontend)#newName: ${image_prefix}/pipeline-dashboard-\1#" "$overlay"
for f in "$ROOT_DIR/deploy/argocd/project.yaml" "$ROOT_DIR/deploy/argocd/application.yaml"; do
  sed -i.bak "s#https://github.com/[^/]*/[^/]*\.git#https://github.com/${owner}/${repo}.git#" "$f"
done
rm -f "$overlay.bak" "$ROOT_DIR"/deploy/argocd/*.bak
info "Images: ${image_prefix}/pipeline-dashboard-{backend,frontend}"
info "Argo CD source: https://github.com/${owner}/${repo}.git"
echo "Commit and push these changes, then run deploy/scripts/argocd-install.sh."
