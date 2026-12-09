#!/usr/bin/env bash
# Create or update the pipeline-dashboard-secrets Secret from the project .env.
# Values never go into Git. An existing PostgreSQL password is kept, so the
# database stays readable across re-runs.
source "$(dirname "$0")/common.sh"
require_cluster

kubectl get namespace "$NAMESPACE" >/dev/null 2>&1 || kubectl create namespace "$NAMESPACE" >/dev/null
kubectl label namespace "$NAMESPACE" pod-security.kubernetes.io/enforce=restricted --overwrite >/dev/null

existing_pw=$(kubectl -n "$NAMESPACE" get secret pipeline-dashboard-secrets -o jsonpath='{.data.POSTGRES_PASSWORD}' 2>/dev/null | base64 --decode 2>/dev/null || true)
pg_user=$(env_value K8S_POSTGRES_USER); pg_user=${pg_user:-dashboard}
pg_db=$(env_value K8S_POSTGRES_DB); pg_db=${pg_db:-dashboard}
pg_pw=${existing_pw:-$(env_value K8S_POSTGRES_PASSWORD)}
pg_pw=${pg_pw:-$(random_secret)}

argocd_token=$(env_value ARGOCD_WEBHOOK_TOKEN)

kubectl -n "$NAMESPACE" create secret generic pipeline-dashboard-secrets \
  --from-literal=POSTGRES_USER="$pg_user" \
  --from-literal=POSTGRES_PASSWORD="$pg_pw" \
  --from-literal=POSTGRES_DB="$pg_db" \
  --from-literal=DATABASE_URL="postgresql+psycopg://${pg_user}:${pg_pw}@postgres:5432/${pg_db}" \
  --from-literal=GITHUB_OWNER="$(env_value GITHUB_OWNER)" \
  --from-literal=GITHUB_REPO="$(env_value GITHUB_REPO)" \
  --from-literal=GITHUB_TOKEN="$(env_value GITHUB_TOKEN)" \
  --from-literal=GITHUB_WEBHOOK_SECRET="$(env_value GITHUB_WEBHOOK_SECRET)" \
  --from-literal=ARGOCD_WEBHOOK_TOKEN="$argocd_token" \
  --from-literal=ADMIN_TOKEN="$(env_value ADMIN_TOKEN)" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null
info "Secret pipeline-dashboard-secrets is up to date in namespace $NAMESPACE"
