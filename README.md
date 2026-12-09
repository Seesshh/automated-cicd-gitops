# Automated CI/CD Pipeline with GitOps-Based Kubernetes Deployment

A working delivery platform and the dashboard that watches it:

- **GitHub Actions** lints and tests a FastAPI backend and a React frontend, builds both Docker images, publishes them to **GHCR or Docker Hub**, and pins the new image digests in Kustomize manifests.
- **Argo CD** watches those manifests and syncs them to **Minikube**. Git is the only path to the cluster.
- The **Pipeline Dashboard** (the application this repository builds and deploys) records every pipeline run, test report, image, deployment and error. It reads them from GitHub Actions, from Argo CD/Kubernetes, or from its own **local demonstration pipeline**, which runs the real linters, tests and Docker builds on your machine.

Nothing in the dashboard is invented. Every figure comes from a stored record. Deployments the local pipeline records are labelled **Simulated** and never count as Kubernetes deployments or in delivery metrics. The cluster page shows "not connected" until a real cluster answers.

```
GitHub push ─► Actions: lint ─ test ─ build ─ publish ─ pin digest in deploy/k8s/overlays/minikube
                                                                  │ (git commit)
                                                                  ▼
               Minikube ◄─ Argo CD sync (automated, prune, self-heal) ◄─ Git
                  │
                  └─► Pipeline Dashboard (FastAPI + React) ◄─ GitHub API/webhooks, Argo CD notifications, Kubernetes API
```

---

## Docker + Kubernetes demo (for the evaluation)

```bash
deploy/scripts/k8s-demo.sh up --heal     # docker build -> 2 pods on Minikube -> checks -> self-healing -> report
open demo-output/k8s-proof.html          # the proof report (also demo-output/k8s-proof.json)
deploy/scripts/k8s-demo.sh open          # live JSON from the pods at http://localhost:8090
```

The same script runs in CI (`kubernetes-demo` job, kind cluster) and uploads the `k8s-proof` artefact. Details: [HOW_TO_RUN.md, Step 10](HOW_TO_RUN.md).

---

## 1. Quick start (macOS or Linux)

**Step-by-step instructions for macOS: [HOW_TO_RUN.md](HOW_TO_RUN.md).**

Requirements: **Python 3.11+** and **bash**. Node.js **20.19+ or 22.12+** is used if present (Vite 8's native bundler needs it; on older versions npm skips it silently). If Node.js is missing or older, `frontend.sh` installs Node.js 24 LTS into `.tools/node` inside the project, with no sudo and no system-wide changes. Docker is optional.

```bash
unzip automated-cicd-gitops.zip
cd automated-cicd-gitops
chmod +x *.sh scripts/*.sh deploy/scripts/*.sh ci/*.sh   # unzip normally keeps these bits

./run.sh            # installs everything, migrates the DB, starts both services, follows the logs
```

Then open **http://localhost:5173**, go to **Pipelines → Run local pipeline**, and watch the stages run live.

| Script | What it does |
| --- | --- |
| `./setup.sh` | Checks prerequisites, creates `.env` from `.env.example`, creates `backend/venv`, installs `backend/requirements-dev.txt`, runs `npm ci`, applies migrations. Safe to re-run. |
| `./backend.sh` | Creates `backend/venv` if needed, activates it, upgrades pip, installs requirements **only when they changed** (hash stamp), loads `.env`, runs `alembic upgrade head`, starts Uvicorn on port 8000 with reload. Prints `http://localhost:8000/docs`. |
| `./frontend.sh` | Checks Node.js/npm (installs a project-local Node.js 24 LTS if missing or too old), runs `npm ci` **only when `package-lock.json`, the Node.js version or the platform changed**, checks that Vite's native bundler loads (reinstalling once if not), starts Vite. Prints `http://localhost:5173`. |
| `./run.sh` | Starts both. Ctrl+C stops both. `./run.sh -d` starts them in the background (logs in `.run/`). |
| `./stop.sh` | Stops whatever `run.sh -d`, `backend.sh` or `frontend.sh` started. Safe to run when nothing is running. |

Python packages only ever go into `backend/venv`. Set `AUTO_INSTALL_NODE=0` to forbid the Node.js download and get an install hint instead.

### URLs

| URL | What |
| --- | --- |
| http://localhost:5173 | Dashboard (Vite dev server; proxies `/api` to the backend) |
| http://localhost:8000/docs | Swagger UI |
| http://localhost:8000/redoc | ReDoc |
| http://localhost:8000/openapi.json | OpenAPI schema |
| http://localhost:8000/healthz/ready | Readiness (database reachable) |
| http://localhost:8080 | Dashboard under Docker Compose (nginx) |

Run the two services in separate terminals if you prefer: `./backend.sh` in one, `./frontend.sh` in the other.

---

## 2. What works immediately and what needs configuration

| Feature | Out of the box | Needs |
| --- | --- | --- |
| Dashboard, REST API, Swagger, SQLite database, migrations | ✅ | – |
| Local demonstration pipeline: git checkout info, `pip check`, Ruff, pytest + coverage, ESLint, Vitest + coverage | ✅ real tool runs, real reports | – |
| Local Docker image build stage | ✅ when Docker is running | Docker Desktop / Engine (skipped with a reason otherwise) |
| Local "deployment" | ✅ recorded as **Simulated** | – (never reported as a Kubernetes deployment) |
| Live updates (Server-Sent Events, polling fallback) | ✅ | – |
| GitHub Actions runs, jobs, test reports and failed-job logs in the dashboard | – | `GITHUB_OWNER`, `GITHUB_REPO`, `GITHUB_TOKEN` in `.env` (§5) |
| Instant updates from GitHub | – | A repository webhook to a URL GitHub can reach (§5) |
| CI on GitHub (lint, test, build) | ✅ once pushed | – |
| Image publishing | GHCR: ✅ on push to `main` | Docker Hub: `REGISTRY=dockerhub` + 2 secrets (§6) |
| GitOps manifest update by CI | – | `GITOPS_ENABLED=true` repository variable (§6) |
| Kubernetes deployment (without Argo CD) | – | Minikube: `deploy/scripts/minikube-up.sh && deploy/scripts/deploy-local.sh` |
| Argo CD GitOps sync, cluster status and real deployment records | – | Minikube + Argo CD (§7, [deploy/README.md](deploy/README.md)) |

If Kubernetes is not reachable, the Cluster page says so and lists nothing.

---

## 3. Project layout

```
automated-cicd-gitops/
├── backend.sh  frontend.sh  run.sh  stop.sh  setup.sh   # entry points (bash 3.2+)
├── .env.example                 # every setting, documented; copied to .env
├── docker-compose.yml           # postgres + migrate + api + worker + nginx frontend
├── scripts/lib.sh               # shared helpers for the root scripts
├── backend/                     # FastAPI service
│   ├── app/
│   │   ├── main.py              # app factory, lifespan (scheduler, local runner)
│   │   ├── config.py db.py models.py schemas.py errors.py security.py events.py
│   │   ├── api/routes/          # system, runs, delivery, actions, events (SSE)
│   │   ├── services/            # github, cluster, local_pipeline, parsers, reports, metrics
│   │   ├── background.py        # GitHub/cluster pollers, retention
│   │   ├── worker.py            # stand-alone poller process (Compose/K8s)
│   │   └── smoke.py             # post-deploy smoke test (Argo CD PostSync hook)
│   ├── migrations/              # Alembic
│   ├── tests/                   # pytest suite + report fixtures
│   ├── requirements.txt         # pinned runtime deps
│   ├── requirements-dev.txt     # + pytest, pytest-cov, ruff
│   └── Dockerfile
├── frontend/                    # React 19 + Vite 8 + Tailwind 4 + TanStack Query
│   ├── src/pages/               # Overview, Pipelines, RunDetail, Tests, Images, Deployments, Cluster, Errors, System
│   ├── src/components/ src/api/ src/hooks/ src/lib/ src/test/
│   ├── nginx/default.conf.template
│   └── Dockerfile
├── .github/workflows/ci.yml     # CI/CD pipeline
├── .github/dependabot.yml
├── ci/                          # build_report.py (pipeline-report artefact), pin_image.sh (GitOps update)
└── deploy/
    ├── README.md                # Minikube + Argo CD guide
    ├── k8s/base/                # Namespace, ConfigMap, Secret template, Postgres, API, worker, frontend, HPA, PDB, Jobs
    ├── k8s/overlays/minikube/   # GitOps target (registry images, pinned by CI)
    ├── k8s/overlays/local/      # images built inside Minikube, kubectl apply
    ├── k8s/demo/                # Docker + Kubernetes demo: 2 pods of the backend image + Service + RBAC
    ├── k8s/components/network-policies/
    ├── argocd/                  # AppProject, Application, notifications, RBAC
    └── scripts/                 # minikube-up, deploy-local, k8s-demo, argocd-install, configure-gitops, k8s-secrets, teardown
```

Generated and never packaged: `backend/venv`, `frontend/node_modules`, `.tools/`, `backend/data/` (SQLite), `.run/`, `.env`, `demo-output/`.

---

## 4. The dashboard

| Page | Shows |
| --- | --- |
| Overview | Run count, success rate and median duration (30 days), open errors, latest run with its stages, latest deployment, cluster/Argo CD state, latest test results, delivery performance (real deployments only) |
| Pipelines | Every run (GitHub or local) with filters by source, status and branch. **Run local pipeline** is here. |
| Run detail | Stage timeline with logs for failed stages, tests, lint results, images, details |
| Test reports | Pass-rate and coverage trends per suite, latest failures |
| Images | Every image built, with tag, digest, size and whether it was pushed |
| Deployments | Kubernetes deployments (from CI/Argo CD) and simulated local ones, clearly separated |
| Kubernetes & Argo CD | Live namespace workloads, pods, events, Argo CD sync/health and history (read-only) |
| Logs & errors | De-duplicated errors from every source; resolve or reopen them |
| System | Configured integrations, collector status, database and versions |

Actions (run pipeline, sync GitHub, refresh cluster, resolve errors) are open locally. Set `ADMIN_TOKEN` in `.env` to require `Authorization: Bearer <token>`. You enter it once in the sidebar ("Set admin token") and it stays in that browser tab only.

### API overview

All endpoints are documented at `/docs`. Errors use RFC 9457 `application/problem+json`.

```
GET  /healthz/live  /healthz/ready  /api/v1/version  /api/v1/system/status  /api/v1/overview
GET  /api/v1/runs[?source&status&conclusion&branch&page&per_page]   /api/v1/runs/{id}
GET  /api/v1/runs/{id}/tests  /api/v1/runs/{id}/quality  /api/v1/runs/{id}/images
GET  /api/v1/tests/trends  /api/v1/images  /api/v1/deployments  /api/v1/deployments/{id}
GET  /api/v1/cluster                  POST /api/v1/cluster/refresh
GET  /api/v1/errors                   PATCH /api/v1/errors/{id}
POST /api/v1/pipelines/local          (202; 409 while a run is active)
POST /api/v1/github/sync
POST /api/v1/webhooks/github          (X-Hub-Signature-256 verified)
POST /api/v1/webhooks/argocd          (Bearer ARGOCD_WEBHOOK_TOKEN)
GET  /api/v1/events/stream            (Server-Sent Events, Last-Event-ID replay)
```

Example:

```bash
curl -s -X POST localhost:8000/api/v1/pipelines/local -H 'content-type: application/json' \
     -d '{"include_docker": true, "include_frontend": true}'
curl -s localhost:8000/api/v1/runs | python3 -m json.tool | head -40
```

### The local demonstration pipeline

The stages mirror `ci.yml`:

1. **checkout** – Git commit, branch and uncommitted changes. Works without Git.
2. **dependencies** – `pip check` for the backend, and checks that Node and `node_modules` are present.
3. **backend-lint** – `ruff check` (JSON) and `ruff format --check`.
4. **backend-test** – `pytest` with JUnit XML and coverage JSON, stored per test case.
5. **frontend-lint** – ESLint (JSON).
6. **frontend-test** – Vitest with JUnit and coverage summary.
7. **docker-build** – Builds both images when Docker is running and every gate passed. Otherwise it is skipped with the reason.
8. **publish** – Always skipped locally. Only CI pushes images.
9. **deploy** – Records a **Simulated** deployment only if nothing failed. Nothing is deployed anywhere.

`LOCAL_PIPELINE_DOCKER=auto|true|false` controls stage 7. Only one run at a time. Runs interrupted by a restart are marked as cancelled on start-up.

### Docker Compose (production-like, PostgreSQL)

```bash
cp -n .env.example .env
docker compose up --build -d      # http://localhost:8080 ; API docs at http://localhost:8000/docs
docker compose logs -f backend worker
docker compose down               # add -v to drop the database volume
```

Compose runs migrations as a one-off service. It then starts the API (no background jobs), a separate worker for the GitHub and cluster pollers, and nginx serving the built frontend. The local demonstration pipeline is turned off inside containers, because it needs the source tree and toolchains.

---

## 5. Connecting GitHub Actions to the dashboard

1. Push this project to a GitHub repository (§6).
2. Create a **fine-grained personal access token** limited to that repository, with read-only **Actions**, **Contents** and **Metadata** permissions.
3. In `.env`:
   ```
   GITHUB_OWNER=<your user or org>
   GITHUB_REPO=automated-cicd-gitops
   GITHUB_WORKFLOW_FILE=ci.yml
   GITHUB_TOKEN=<the token>
   ```
4. Restart `./backend.sh`. The backend polls every `GITHUB_POLL_SECONDS` (default 30, using ETags, so idle polls are cheap). It stores runs, jobs and steps, downloads the `pipeline-report` artefact (JUnit, coverage, Ruff/ESLint, image metadata and GitOps commit), and fetches logs of failed jobs. **Pipelines → Sync from GitHub now** forces a poll.
5. *(Optional, for instant updates)* Expose the backend publicly (for example `cloudflared tunnel --url http://localhost:8000` or `ngrok http 8000`). Then add a webhook under **Repository → Settings → Webhooks**:
   - Payload URL `https://<public-host>/api/v1/webhooks/github`
   - Content type `application/json`
   - Secret: a random string, also set as `GITHUB_WEBHOOK_SECRET` in `.env`
   - Events: **Workflow runs** and **Workflow jobs**

   Unsigned or wrongly signed deliveries are rejected, and redelivered events are de-duplicated.

The token stays in `.env` (git-ignored) or, in Kubernetes, in a Secret created from `.env` by `deploy/scripts/k8s-secrets.sh`. It never goes into Git.

---

## 6. GitHub Actions configuration (`.github/workflows/ci.yml`)

Triggers: push to `main`, pull requests to `main`, and manual dispatch.

| Job | Steps |
| --- | --- |
| `backend` | Python 3.14, `pip install -r requirements-dev.txt`, `ruff check`, `ruff format --check`, Alembic upgrade **and** `alembic check` against a PostgreSQL 18 service, `pytest --cov-fail-under=80`, JUnit and coverage uploaded |
| `frontend` | Node 24, `npm ci`, ESLint, `tsc` type check, Vitest with coverage, `vite build` |
| `images` | Matrix backend/frontend. Buildx with GHA cache, tags `sha-<short>` and `main`, OCI labels. **Pushes only on `main` and only when credentials exist.** PRs build `linux/amd64` without pushing. |
| `gitops` | Only on push to `main` with `GITOPS_ENABLED=true`. Pins `image@sha256:digest` in `deploy/k8s/overlays/minikube`, commits with `[skip ci]` and a `Source-Commit` trailer, and retries on push races. An ancestry guard stops an older run overwriting a newer pin. |
| `kubernetes-demo` | After the backend tests. Creates a kind cluster, builds the backend image with Docker, runs it as 2 pods (`deploy/k8s/demo`), calls the Service from inside the cluster, deletes a pod to prove self-healing, uploads `k8s-proof` (JSON + HTML) and writes the checklist to the job summary. |
| `report` | Always runs. Assembles the `pipeline-report` artefact the dashboard ingests. |

Push to GitHub:

```bash
git init -b main && git add -A && git commit -m "Initial import"
gh repo create automated-cicd-gitops --public --source . --push     # or create it on github.com and:
# git remote add origin https://github.com/<you>/automated-cicd-gitops.git && git push -u origin main
```

Repository settings (**Settings → Secrets and variables → Actions**):

| Kind | Name | Value |
| --- | --- | --- |
| Variable | `REGISTRY` | `ghcr` (default) or `dockerhub` |
| Variable | `DOCKERHUB_NAMESPACE` | Docker Hub user or org (only for `dockerhub`) |
| Variable | `GITOPS_ENABLED` | `true` to let CI update the manifests |
| Variable | `GITOPS_REPOSITORY` | optional `owner/repo` of a separate GitOps repository |
| Variable | `IMAGE_PLATFORMS` | optional, default `linux/amd64,linux/arm64` |
| Secret | `DOCKERHUB_USERNAME`, `DOCKERHUB_TOKEN` | only for Docker Hub (use an access token, not your password) |
| Secret | `GITOPS_DEPLOY_KEY` | only with `GITOPS_REPOSITORY` (SSH deploy key with write access) |

Also set **Settings → Actions → General → Workflow permissions → Read and write**, so the `gitops` job can push the manifest commit with the built-in `GITHUB_TOKEN`. If `main` is branch-protected, allow GitHub Actions to bypass it, or use a separate GitOps repository with a deploy key.

### Registry: GHCR (default)

No secret needed: the workflow logs in with `GITHUB_TOKEN` (`packages: write` is granted to the `images` job). Images are published as `ghcr.io/<owner>/pipeline-dashboard-backend` and `ghcr.io/<owner>/pipeline-dashboard-frontend`. New GHCR packages are **private**. For Minikube to pull them, either make both packages public (**Package → Package settings → Change visibility**) or create an image pull secret (see [deploy/README.md](deploy/README.md)).

### Registry: Docker Hub

1. Create the repositories `pipeline-dashboard-backend` and `pipeline-dashboard-frontend` on Docker Hub (or let the first push create them).
2. Create an access token under **Account settings → Personal access tokens** with Read & Write scope.
3. Set the variable `REGISTRY=dockerhub` (and `DOCKERHUB_NAMESPACE` if it differs from your GitHub owner) and the secrets `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`.
4. Point the manifests at Docker Hub: `deploy/scripts/configure-gitops.sh <github-owner> automated-cicd-gitops dockerhub:<namespace>`.

Without credentials the images are still built and tested, a warning annotation explains why nothing was pushed, and the `gitops` job leaves the manifests unchanged.

---

## 7. Minikube and Argo CD (summary)

Full guide: **[deploy/README.md](deploy/README.md)**.

```bash
deploy/scripts/minikube-up.sh                          # start Minikube (4 CPU, 6 GB) + metrics-server

# A) Real Kubernetes deployment without GitHub or a registry:
deploy/scripts/deploy-local.sh                         # builds images inside Minikube, applies overlays/local
minikube service frontend -n pipeline-dashboard

# B) Full GitOps:
deploy/scripts/configure-gitops.sh <github-owner>      # point manifests + Argo CD at your repo/registry
git commit -am "Configure GitOps" && git push          # CI publishes images and pins digests
deploy/scripts/argocd-install.sh                       # Argo CD v3.5.7 + Application (automated sync)
```

To see the cluster from the dashboard running on your laptop, keep `KUBERNETES_ENABLED=auto`. The backend reads `~/.kube/config` (the Minikube context). Inside the cluster it uses a read-only ServiceAccount.

---

## 8. Tests

```bash
# backend (inside the project venv)
cd backend && venv/bin/python -m ruff check . && venv/bin/python -m ruff format --check . \
  && venv/bin/python -m pytest --cov=app --cov-report=term-missing
# frontend
cd frontend && npm run lint && npm run typecheck && npm run test:coverage && npm run build
```

Results at packaging time (Linux, Python 3.13, Node 22; CI uses Python 3.14 and Node 24):

| Suite | Result |
| --- | --- |
| Backend pytest | 39 passed, coverage ≈ 85 % (CI gate 80 %) |
| Backend Ruff | check and format clean |
| Frontend Vitest | 30 passed, line coverage ≈ 85 % (gate 70 %) |
| Frontend ESLint / `tsc` / `vite build` | clean |
| `ci.yml` | actionlint clean |
| Kubernetes manifests | kubeconform (Kubernetes 1.35 schemas): all resources valid in both overlays |

The tests isolate themselves from your `.env` (temporary SQLite database, integrations off) and need no network.

---

## 9. Configuration reference

Every variable is documented in [`.env.example`](.env.example). The most important ones:

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | SQLite `backend/data/dashboard.db` | Any SQLAlchemy URL. PostgreSQL in Compose and Kubernetes. |
| `ADMIN_TOKEN` | empty | Protects actions when set |
| `LOCAL_PIPELINE_ENABLED` / `LOCAL_PIPELINE_DOCKER` | `true` / `auto` | Local demonstration pipeline |
| `GITHUB_*` | empty | GitHub integration (§5) |
| `KUBERNETES_ENABLED` | `auto` | `auto` uses in-cluster config or `~/.kube/config` when reachable |
| `K8S_NAMESPACE`, `ARGOCD_NAMESPACE`, `ARGOCD_APP_NAME` | `pipeline-dashboard`, `argocd`, `pipeline-dashboard` | What the cluster page watches |
| `ARGOCD_WEBHOOK_TOKEN` | empty | Shared token for Argo CD Notifications → backend |
| `VITE_PORT`, `VITE_BACKEND_URL` | `5173`, `http://localhost:8000` | Dev server port and proxy target |

Variables already set in your shell take precedence over `.env`.

---

## 10. Troubleshooting

| Symptom | Fix |
| --- | --- |
| `Cannot find native binding` (Rolldown/Vite) | Node.js older than 20.19 / 22.12. Run `./frontend.sh` again: it installs a project-local Node.js 24 and reinstalls `node_modules`. |
| `Python 3.11+ is required` | macOS: `brew install python@3.13`. Debian/Ubuntu: `sudo apt install python3 python3-venv`. |
| `Port 8000 is already in use` | `./stop.sh`, or set `BACKEND_PORT` (and `VITE_BACKEND_URL`) in `.env` |
| Requirements changed but nothing reinstalled | Delete `backend/venv/.requirements.sha256` (or the whole `backend/venv`) |
| Frontend stages skipped in the local pipeline | Run `./frontend.sh` once so `node_modules` exists |
| Docker stage skipped | Start Docker Desktop. `docker info` must work. |
| Cluster page says "not connected" | `minikube status`, `kubectl config current-context`. See [deploy/README.md](deploy/README.md). |
| GitHub runs do not appear | Check **System** for the collector error. The token needs Actions: read on the repo. |

## Design notes and deviations from the blueprint

- **SQLite locally, PostgreSQL in Compose, CI and Kubernetes.** Migrations are written to work on both (batch mode for SQLite). CI runs `alembic check` against PostgreSQL.
- **Single repository with `deploy/`.** A separate GitOps repository is supported through `GITOPS_REPOSITORY` and `GITOPS_DEPLOY_KEY`.
- **Kubernetes Secret created from `.env` by script** instead of Sealed Secrets. `secret.example.yaml` documents the keys. Nothing secret is committed.
- **Live updates use an outbox table plus Server-Sent Events.** This works across API replicas without Redis.
- **NetworkPolicies are an opt-in Kustomize component**, because Minikube's default CNI does not enforce them.
