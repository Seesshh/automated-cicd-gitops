# Deploying to Minikube with Argo CD

This guide takes the Pipeline Dashboard from your laptop to a real Kubernetes cluster in two ways:

- **A. Direct deployment.** Images are built inside Minikube and applied with `kubectl`. No GitHub, registry or Argo CD needed. Use it to check the manifests and the cluster pages of the dashboard.
- **B. GitOps.** GitHub Actions publishes images and pins their digests in `deploy/k8s/overlays/minikube`. Argo CD syncs that path to the cluster. This is the target architecture.

Both deploy the same base (`deploy/k8s/base`):

| Resource | Notes |
| --- | --- |
| Namespace `pipeline-dashboard` | Pod Security Admission `restricted` |
| ConfigMap `backend-config` | Generated from `base/backend-config.env` (hash suffix, so changes roll pods) |
| Secret `pipeline-dashboard-secrets` | **Not in Git.** Created from `.env` by `scripts/k8s-secrets.sh`. Keys are listed in `base/secret.example.yaml`. |
| StatefulSet + Service `postgres` | PostgreSQL 18, 1 Gi PVC (wave 0) |
| Job `db-migrate` | `alembic upgrade head`. Argo CD Sync hook, wave 1. |
| Deployment `backend-api` + Service `backend:8000` | 2–4 replicas (HPA), PDB, liveness/readiness/startup probes, read-only root FS, non-root (wave 2) |
| Deployment `backend-worker` | Single replica running the GitHub and cluster pollers, health on :8001 |
| Deployment + Service `frontend:80` | nginx-unprivileged, 2 replicas, NodePort **30080** in both overlays |
| ServiceAccount `dashboard-reader` + Role | Read-only access to the namespace (and to Argo CD Applications through `argocd/worker-rbac.yaml`) |
| Job `smoke-test` | Argo CD PostSync hook. Checks readiness, version and the API through the Service. |

Prerequisites: [Docker](https://docs.docker.com/get-docker/) (Minikube's driver), [minikube](https://minikube.sigs.k8s.io/docs/start/) and [kubectl](https://kubernetes.io/docs/tasks/tools/). On macOS: `brew install minikube kubectl` plus Docker Desktop.

All scripts read settings from the project `.env` and the namespace from `K8S_NAMESPACE` (default `pipeline-dashboard`). Run them from the project root.

---

## 1. Start Minikube

```bash
deploy/scripts/minikube-up.sh
# Optional knobs: MINIKUBE_CPUS=4 MINIKUBE_MEMORY=6g MINIKUBE_DRIVER=docker WITH_CALICO=1
```

This reuses a running cluster, enables `metrics-server` (the HPA needs it) and prints the nodes. `WITH_CALICO=1` starts Minikube with Calico, so the opt-in NetworkPolicies (`k8s/components/network-policies`) are enforced.

## Docker + Kubernetes demo (quickest proof)

```bash
deploy/scripts/k8s-demo.sh up --heal
```

Builds the backend image with Docker, loads it into Minikube (or kind / Docker Desktop), deploys `k8s/demo` (namespace `pipeline-demo`: a 2-replica Deployment running `python -m app.podinfo --serve`, a Service and a pod-reader Role), calls the Service from inside the cluster, deletes a pod to show self-healing and writes `demo-output/k8s-proof.json` and `.html`. See HOW_TO_RUN.md, Step 10.

## 2A. Direct deployment (no GitHub)

```bash
deploy/scripts/deploy-local.sh
minikube service frontend -n pipeline-dashboard        # opens the dashboard
# or: kubectl -n pipeline-dashboard port-forward svc/frontend 8081:80  ->  http://localhost:8081
```

The script:
1. Builds `pipeline-dashboard-backend:local` and `pipeline-dashboard-frontend:local` with Docker and loads them into Minikube (`minikube image load`).
2. Creates or updates the Secret from `.env`.
3. Re-creates the migration Job and applies `overlays/local`.
4. Waits for Postgres, the migration and all three Deployments.

Re-run it after code changes.

Check the deployment:

```bash
kubectl -n pipeline-dashboard get pods,svc,hpa,jobs
kubectl -n pipeline-dashboard logs deploy/backend-api
kubectl -n pipeline-dashboard port-forward svc/backend 8000:8000   # Swagger at http://localhost:8000/docs
```

## 2B. GitOps with Argo CD

### Step 1: point the manifests at your repository and registry

```bash
deploy/scripts/configure-gitops.sh <github-owner>                                   # GHCR
deploy/scripts/configure-gitops.sh <github-owner> automated-cicd-gitops dockerhub:<namespace>   # Docker Hub
git add -A && git commit -m "Configure GitOps" && git push -u origin main
```

This rewrites the image names in `overlays/minikube/kustomization.yaml` and the `repoURL` in `argocd/project.yaml` and `argocd/application.yaml`.

### Step 2: let CI publish and pin images

In the GitHub repository (**Settings → Secrets and variables → Actions**):
- Set the variable `GITOPS_ENABLED=true`. For Docker Hub, also set `REGISTRY=dockerhub` plus the `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` secrets.
- Under **Settings → Actions → General → Workflow permissions**, choose **Read and write**.

Every push to `main` then:
1. Publishes `…/pipeline-dashboard-{backend,frontend}:sha-<short>` and `:main`.
2. Commits `newTag: sha-<short>@sha256:<digest>` to `deploy/k8s/overlays/minikube/kustomization.yaml` as `deploy(minikube): <sha> … [skip ci]`, with `Source-Commit` and `Pipeline-Run` trailers.
3. Records that GitOps commit in the `pipeline-report` artefact. The dashboard matches it against the revision Argo CD syncs, so each Kubernetes deployment links back to the run that built it.

**GHCR images are private by default.** Minikube needs either:
- **Public packages (simplest):** on GitHub, open each package (`pipeline-dashboard-backend`, `pipeline-dashboard-frontend`) and choose **Package settings → Change visibility → Public**.
- **A pull secret for the whole cluster:**
  ```bash
  minikube addons configure registry-creds   # answer "y" for Docker registry: server ghcr.io, user <github-user>, password <PAT with read:packages>
  minikube addons enable registry-creds
  ```

### Step 3: install Argo CD and register the application

```bash
deploy/scripts/argocd-install.sh                     # repo URL from `git remote get-url origin`
# or: deploy/scripts/argocd-install.sh https://github.com/<owner>/automated-cicd-gitops.git
```

The script:
1. Installs **Argo CD v3.5.7** (`kubectl apply --server-side --force-conflicts`; override with `ARGOCD_VERSION`).
2. Shortens Git polling to 60 s.
3. Configures Argo CD Notifications to call `POST /api/v1/webhooks/argocd` on the in-cluster backend, using the bearer token `ARGOCD_WEBHOOK_TOKEN` from `.env`.
4. Creates the application Secret and the read-only RBAC.
5. Registers the `pipeline-dashboard` AppProject and Application with automated sync, prune, self-heal and retries.

It finishes by printing the Argo CD admin password.

```bash
kubectl -n argocd get application pipeline-dashboard           # SYNC STATUS / HEALTH
kubectl -n argocd port-forward svc/argocd-server 8443:443      # https://localhost:8443 (admin / printed password)
minikube service frontend -n pipeline-dashboard                 # the dashboard, once Healthy
```

Sync order: Namespace and ConfigMap (wave −1), then Postgres (0), then the `db-migrate` hook (1), then API, worker and frontend (2). The `smoke-test` PostSync hook runs last. If it fails, the sync is marked failed and the dashboard records a failed deployment.

Set `ARGOCD_WEBHOOK_TOKEN` (any long random string, e.g. `openssl rand -hex 32`) in `.env` **before** running the script. Without it, Argo CD sends no notifications, but the worker still polls the Application every `CLUSTER_POLL_SECONDS`.

### Step 4: watch a change flow through

```bash
# change something visible, e.g. the app description in backend/app/main.py
git commit -am "Change description" && git push
```

1. GitHub Actions runs `backend`, `frontend`, `images`, `gitops` and `report`.
2. The `gitops` job commits the new digest.
3. Argo CD notices within about 60–75 s (or sooner if you press **Refresh** in its UI) and syncs.
4. Pods roll, `smoke-test` passes, and the Application becomes *Synced / Healthy*.
5. The dashboard (in-cluster, or on your laptop with `KUBERNETES_ENABLED=auto`) shows the run, the images, the deployment with its Git revision, and the cluster state.

### Rolling back

Git is the source of truth, so roll back in Git:

```bash
git revert <gitops-commit>     # the "deploy(minikube): …" commit
git push
```

Argo CD syncs the previous digest. Use `argocd app rollback` only in an emergency: auto-sync must be disabled first, and Git will win again once it is re-enabled.

---

## Seeing the cluster from the dashboard on your laptop

With Minikube running, `kubectl config current-context` is `minikube` and `KUBERNETES_ENABLED=auto` is set in `.env`. In that case `./backend.sh` reads the cluster through `~/.kube/config`. The **Kubernetes & Argo CD** page shows workloads, pods, events and the Argo CD Application, and real deployments appear under **Deployments**. Set `KUBERNETES_ENABLED=false` to turn this off.

The backend only **reads** from the cluster. It never creates, changes or deletes anything there. Argo CD is the only writer.

## Network policies (optional)

```bash
WITH_CALICO=1 deploy/scripts/minikube-up.sh    # on a fresh cluster (minikube delete first)
```

Then uncomment the `components:` block in `overlays/minikube/kustomization.yaml` (or `overlays/local`). This allows only frontend→backend, backend/worker→postgres, the hooks, Argo CD notifications→backend, and DNS/egress for the API pollers.

## Tear down

```bash
deploy/scripts/teardown.sh             # removes the Application and the namespace
deploy/scripts/teardown.sh --argocd    # also removes Argo CD
minikube delete                        # removes the cluster
```

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Pods in `ImagePullBackOff` | GHCR packages private (see Step 2), or CI has not published yet: `kubectl -n pipeline-dashboard describe pod <pod>` |
| Application `OutOfSync`, repo errors | Repository private: add it in Argo CD (**Settings → Repositories**) with a read-only token, or make it public |
| `db-migrate` failed | `kubectl -n pipeline-dashboard logs job/db-migrate`. Is the Secret present? (`kubectl -n pipeline-dashboard get secret pipeline-dashboard-secrets`) |
| HPA `<unknown>` targets | `minikube addons enable metrics-server` and wait a minute |
| Dashboard shows "Kubernetes not connected" | On the laptop: `kubectl get ns` must work. In-cluster: `kubectl -n pipeline-dashboard logs deploy/backend-worker`. |
| No Argo CD events in the dashboard | `ARGOCD_WEBHOOK_TOKEN` must match in `.env`, `argocd-notifications-secret` and the app Secret. Re-run `deploy/scripts/argocd-install.sh` after changing it. |
