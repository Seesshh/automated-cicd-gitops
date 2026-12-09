#!/usr/bin/env bash
# Pin newly published images in the GitOps overlay and push the commit.
#
#   ci/pin_image.sh <gitops-checkout-dir> <overlay-path> <images-dir> <out-deploy-json>
#
# <images-dir> holds backend.json / frontend.json written by the build job.
# Guard: if the overlay already pins a release built from a commit that is NOT
# an ancestor of this one, a newer release is live and we leave it alone.
set -euo pipefail

GITOPS_DIR=$1 OVERLAY=$2 IMAGES_DIR=$3 OUT=$4
KUSTOMIZATION="$GITOPS_DIR/$OVERLAY/kustomization.yaml"
[[ -f "$KUSTOMIZATION" ]] || { echo "::error::$KUSTOMIZATION not found"; exit 1; }

current_source=$(git -C "$GITOPS_DIR" log -1 --format=%B -- "$OVERLAY" | sed -n 's/^Source-Commit: //p' | head -1)
if [[ -n "$current_source" && "$current_source" != "$GITHUB_SHA" ]]; then
  if git cat-file -e "$current_source^{commit}" 2>/dev/null && ! git merge-base --is-ancestor "$current_source" "$GITHUB_SHA"; then
    echo "::notice::Overlay pins $current_source, which is not an ancestor of $GITHUB_SHA; skipping to avoid rolling back."
    echo '{}' > "$OUT"
    exit 0
  fi
fi

pins=()
for f in "$IMAGES_DIR"/*.json; do
  component=$(jq -r .component "$f")
  pushed=$(jq -r .pushed "$f")
  [[ "$pushed" == "true" ]] || { echo "::error::$component was not pushed; refusing to pin it"; exit 1; }
  ref="$(jq -r .repository "$f"):$(jq -r '.tags[0]' "$f")@$(jq -r .digest "$f")"
  (cd "$GITOPS_DIR/$OVERLAY" && kustomize edit set image "pipeline-dashboard-$component=$ref")
  pins+=("$component=$ref")
done

cd "$GITOPS_DIR"
git config user.name "pipeline-bot"
git config user.email "pipeline-bot@users.noreply.github.com"
git add "$OVERLAY/kustomization.yaml"
if git diff --cached --quiet; then
  echo "::notice::Images already pinned; nothing to commit."
else
  subject=$(git -C "$GITHUB_WORKSPACE" log -1 --format=%s "$GITHUB_SHA" 2>/dev/null || echo "release")
  git commit -q -m "deploy(minikube): ${GITHUB_SHA:0:7} ${subject} [skip ci]" \
    -m "Source-Commit: $GITHUB_SHA" -m "Pipeline-Run: $GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"
  for attempt in 1 2 3; do
    if git push -q origin HEAD; then break; fi
    [[ $attempt == 3 ]] && { echo "::error::push failed three times"; exit 1; }
    git pull -q --rebase origin "$(git rev-parse --abbrev-ref HEAD)"
  done
fi

revision=$(git rev-parse HEAD)
images_json=$(printf '%s\n' "${pins[@]}" | jq -R 'split("=") | {(.[0]): (.[1:] | join("="))}' | jq -s add)
jq -n --arg rev "$revision" --arg repo "${GITOPS_REPOSITORY:-$GITHUB_REPOSITORY}" --argjson images "$images_json" \
  '{environment: "minikube", gitops_repository: $repo, gitops_revision: $rev, images: $images}' > "$OUT"
echo "Pinned: ${pins[*]} at GitOps revision $revision"
