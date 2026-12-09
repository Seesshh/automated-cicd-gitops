# How to run the project, step by step (macOS)

These steps also work on Linux. Every command goes into **Terminal** (Applications → Utilities → Terminal). Type or paste one block at a time and wait for it to finish before moving on.

---

## Step 1: Check the prerequisites

```bash
python3 --version
node --version
git --version
```

| Tool | Needed | If it's missing or too old |
| --- | --- | --- |
| **Python 3.11 or newer** | yes | `brew install python@3.13` |
| **Node.js 20.19+ or 22.12+** | yes, but installed for you | Nothing to do: `./frontend.sh` installs Node.js 24 inside the project folder (`.tools/node`). To install it system-wide instead: `brew install node@24`, or `nvm install 24`. |
| git | recommended | `xcode-select --install` |
| Docker Desktop | for Step 9–10 | Docker build stage, Docker Compose and the Kubernetes demo |
| minikube + kubectl | for Step 10–11 | `brew install minikube kubectl` |

> **Node.js 20.17 (or any 20.x below 20.19, or 22.x below 22.12) is too old.** On those versions npm silently skips Vite's native bundler, and the frontend fails with *"Cannot find native binding"*. The scripts now detect this and fix it for you (Step 4).

> If you use **conda** and your prompt shows `(base)`, that's fine: the scripts create their own Python environment in `backend/venv`. A line like `Error while loading conda entry point …` comes from your conda installation, not from this project, and can be ignored.

---

## Step 2: Unzip the project

```bash
cd ~/Downloads
unzip -o automated-cicd-gitops.zip
cd automated-cicd-gitops
```

If you're replacing an older copy and you edited `.env` in it, copy that `.env` into the new folder first. Otherwise just delete the old folder.

If you get `permission denied` when you run a script later, run this once:

```bash
chmod +x *.sh scripts/*.sh deploy/scripts/*.sh ci/*.sh
```

---

## Step 3: (Recommended) Make it a Git repository

The local pipeline shows the commit and branch it ran on. It still works without Git.

```bash
git init -b main
git add -A
git commit -m "Initial import"
```

---

## Step 4: One-time setup

```bash
./setup.sh
```

What it does:

1. Checks Python and Node.js. If Node.js is missing or too old, it downloads Node.js 24 into `.tools/node`. That copy is used only by this project and needs no sudo.
2. Creates `.env` from `.env.example`.
3. Creates `backend/venv` and installs the Python packages **into the venv only**.
4. Runs `npm ci` and checks that Vite's native bundler loads. If it doesn't, it reinstalls once and then stops with a clear message.
5. Creates the SQLite database and applies the migrations.

It takes about 1–2 minutes the first time. Running it again only reinstalls what changed.

Expected ending:

```
✓ Setup complete. Next:
    ./backend.sh    (terminal 1)  -> http://localhost:8000/docs
    ./frontend.sh   (terminal 2)  -> http://localhost:5173
    or ./run.sh to start both
```

---

## Step 5: Start the application

**Option A: one command (easiest)**

```bash
./run.sh
```

This starts the backend, waits until it's ready, then starts the frontend and shows both logs. Press **Ctrl+C** to stop both.

To keep your terminal free instead, run `./run.sh -d`, which starts both in the background. Stop them later with `./stop.sh`.

**Option B: two terminals**

Terminal 1:

```bash
cd ~/Downloads/automated-cicd-gitops
./backend.sh
```

Wait for `Uvicorn running on http://127.0.0.1:8000`.

Terminal 2:

```bash
cd ~/Downloads/automated-cicd-gitops
./frontend.sh
```

Wait for `Local: http://localhost:5173/`.

---

## Step 6: Open the dashboard and use it

| Open | What you'll see |
| --- | --- |
| **http://localhost:5173** | The dashboard |
| **http://localhost:8000/docs** | The API (Swagger): try any endpoint with "Try it out" |

1. Go to **Pipelines** and click **Run local pipeline**.
2. The run page opens. Watch the stages update live: checkout → dependency check → Ruff → pytest → ESLint → Vitest → Docker build → publish → deploy. It takes about 20–40 s.
3. Look at **Test reports** (pass rate and coverage), **Images** (if Docker was running), **Deployments** (the run's deployment is marked **Simulated**), and **Logs & errors**.
4. **Kubernetes & Argo CD** says *not connected*. That's correct until you start Minikube (Step 10).

The Docker build stage runs only if Docker Desktop is running. Otherwise it is skipped with the reason shown.

---

## Step 7: Stop everything

```bash
./stop.sh
```

If you used `./run.sh` without `-d`, Ctrl+C is enough.

---

## Step 8: Run the tests yourself

```bash
# backend: lint + 47 tests with coverage
cd backend
venv/bin/python -m ruff check .
venv/bin/python -m pytest --cov=app
cd ..

# frontend: lint, type check, 30 tests with coverage, production build
cd frontend
npm run lint
npm run typecheck
npm run test:coverage
npm run build
cd ..
```

If you're using the project-local Node.js, put it on your PATH first in that terminal:

```bash
export PATH="$PWD/.tools/node/bin:$PATH"
```

---

## Step 9 (optional): Run the production-like stack with Docker Compose

Needs Docker Desktop running.

```bash
docker compose up --build -d
```

- Dashboard: http://localhost:8080
- API docs: http://localhost:8000/docs

```bash
docker compose down          # stop (add -v to delete the database)
```

Stop `./run.sh` first: both use port 8000.

---

## Step 10: Show Docker and Kubernetes running (the demo pod)

This is the part to show your teacher. One command builds the backend image with **Docker**, runs it as **two pods on Kubernetes** behind a Service, checks everything, and writes a proof report you can open.

**Install once (macOS):**

```bash
brew install minikube kubectl          # Docker Desktop must be installed and running
```

**Run it:**

```bash
deploy/scripts/k8s-demo.sh up --heal
```

What happens, in order (each step prints as it runs):

| Step | Command it runs | What it proves |
| --- | --- | --- |
| 1 | `docker version` | Docker daemon is running |
| 2 | starts Minikube if it isn't running (`deploy/scripts/minikube-up.sh`) | A Kubernetes cluster exists |
| 3 | `docker build -t pipeline-dashboard-backend:local backend/` | Docker builds the pipeline's image |
| 4 | `minikube image load pipeline-dashboard-backend:local` | The image goes straight from Docker into the cluster (no registry) |
| 5 | `kubectl apply -k deploy/k8s/demo` + `kubectl rollout status` | Kubernetes creates a Deployment with 2 pods and a Service |
| 6 | `kubectl exec ... http://pipeline-demo.pipeline-demo.svc.cluster.local/` | The Service answers from inside the cluster with JSON from a pod |
| 7 | `kubectl delete pod <one pod>` and waits | **Self-healing:** Kubernetes replaces the pod by itself |
| 8 | writes `demo-output/k8s-proof.json` and `demo-output/k8s-proof.html` | A report of all of the above, read live from Docker and Kubernetes |

The run ends with a checklist like this (pod names, versions and times are your real values):

```
Docker + Kubernetes proof
  [PASS] Docker daemon is running
  [PASS] Docker built the pipeline image
  [PASS] Kubernetes API server is reachable
  [PASS] All cluster nodes are Ready
  [PASS] Demo pods are Running and Ready
  [PASS] Pods run the image Docker built (no registry pull)
  [PASS] Service answers from inside the cluster
  [PASS] Pods are hardened (non-root, read-only root filesystem)
  [PASS] Self-healing: deleted pipeline-demo-..., replaced by pipeline-demo-... in N s
```

**Show it to the teacher:**

```bash
open demo-output/k8s-proof.html                    # the report, with green ticks (macOS)
kubectl get pods -n pipeline-demo -o wide          # the two running pods
docker images | grep pipeline-dashboard-backend    # the image Docker built
deploy/scripts/k8s-demo.sh open                    # live JSON from the pods -> http://localhost:8090
```

Open **http://localhost:8090** while `open` is running: each refresh returns JSON from inside a pod (pod name, node, pod IP, image, non-root user id and the replicas the Kubernetes API sees). Press Ctrl+C to stop it.

**Live self-healing in front of the teacher** (second terminal):

```bash
kubectl get pods -n pipeline-demo -w               # watch
deploy/scripts/k8s-demo.sh heal                    # or: kubectl delete pod <name> -n pipeline-demo
```

Other commands: `deploy/scripts/k8s-demo.sh proof` (refresh the report), `deploy/scripts/k8s-demo.sh down` (remove the demo).

It also works with Docker Desktop's built-in Kubernetes (Settings → Kubernetes → Enable) or kind; the script detects which one `kubectl` points at.

**The same demo runs inside the CI pipeline.** The `kubernetes-demo` job in `.github/workflows/ci.yml` creates a kind cluster on the GitHub runner and runs `deploy/scripts/k8s-demo.sh up --heal --cluster kind`. On GitHub: **Actions → the run → "kubernetes demo (kind)"** shows the checklist in the job summary, and the `k8s-proof` artefact holds the JSON and HTML report.

---

## Step 11 (optional): The full application on Kubernetes, GitHub Actions and Argo CD

These need your own accounts for the GitHub parts. They're explained in detail elsewhere:

- **GitHub Actions + showing GitHub runs in the dashboard:** README.md §5 and §6
- **Docker Hub or GHCR:** README.md §6
- **Minikube + Argo CD:** deploy/README.md

The whole dashboard on Minikube, no GitHub needed:

```bash
deploy/scripts/minikube-up.sh
deploy/scripts/deploy-local.sh           # builds both images with Docker, loads them into Minikube, applies overlays/local
minikube service frontend -n pipeline-dashboard
```

With this running, the dashboard's **Kubernetes & Argo CD** page shows the live cluster, and `deploy/scripts/k8s-demo.sh proof` lists the dashboard's deployments in its report too.

Full GitOps (Argo CD syncing from your GitHub repository):

```bash
deploy/scripts/configure-gitops.sh <your-github-user>
git commit -am "Configure GitOps" && git push      # CI builds, publishes and pins the image digests
deploy/scripts/argocd-install.sh                   # installs Argo CD and the Application
```

---

## Step 12 (optional): Argo CD without a registry (GitHub repo only)

Argo CD deploys from Git, so the project must be on GitHub. This variant needs no registry and no CI secrets: Argo CD syncs `deploy/k8s/overlays/local`, which uses the images `deploy-local.sh` built and loaded into Minikube.

```bash
brew install gh && gh auth login                       # once
git init -b main 2>/dev/null; git add -A && git commit -m "Initial import"
gh repo create automated-cicd-gitops --public --source . --push
deploy/scripts/configure-gitops.sh <your-github-user>
git commit -am "Point Argo CD at my repository" && git push
ARGOCD_PATH=deploy/k8s/overlays/local deploy/scripts/argocd-install.sh
kubectl -n argocd get application pipeline-dashboard    # SYNC STATUS Synced, HEALTH Healthy
```

Argo CD UI: `kubectl -n argocd port-forward svc/argocd-server 8443:443`, then https://localhost:8443 (accept the certificate warning), user `admin`, password printed by the script.

Show GitOps in action:

```bash
kubectl -n pipeline-dashboard delete deployment frontend      # self-heal: Argo CD recreates it within seconds
# change replicas: 2 -> 3 in deploy/k8s/base/frontend.yaml, then
git commit -am "Scale frontend to 3" && git push              # Argo CD applies it within about 60 s
kubectl -n pipeline-dashboard get pods -w
```

The dashboard's **Kubernetes & Argo CD** page shows the Application as Synced / Healthy with its Git revision.

---

## Suggested order for the final demonstration

1. `./run.sh -d`, open http://localhost:5173 → **Pipelines → Run local pipeline** and narrate the stages.
2. Quality gate: add a failing test (for example `backend/tests/test_gate.py` with `def test_gate(): assert False`), run the pipeline again, show that Docker build, publish and deploy are **skipped**. Delete the file.
3. `deploy/scripts/k8s-demo.sh up --heal` → read the PASS list aloud.
4. `open demo-output/k8s-proof.html`, `kubectl get pods -n pipeline-demo -o wide`, `docker images`.
5. `deploy/scripts/k8s-demo.sh open` → http://localhost:8090 (JSON from a pod).
6. Self-healing live: `kubectl get pods -n pipeline-demo -w` in one terminal, `deploy/scripts/k8s-demo.sh heal` in another.
7. On GitHub (if pushed): the Actions run, the `kubernetes demo (kind)` job summary and the `k8s-proof` artefact.

---

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `Cannot find native binding` / `Cannot find module '@rolldown/binding-darwin-arm64'` | Your Node.js is too old (for example 20.17). Use the latest ZIP and run `./frontend.sh` again: it installs Node.js 24 into the project and reinstalls `node_modules`. To fix an old copy by hand: `brew install node@24` (or `nvm install 24 && nvm use 24`), then `rm -rf frontend/node_modules` and `./frontend.sh`. |
| `Port 8000 is already in use` / `Port 5173 is already in use` | `./stop.sh`. If it persists: `lsof -i :8000` and quit that program, or change `BACKEND_PORT` / `VITE_PORT` in `.env`. |
| `Python 3.11+ is required` | `brew install python@3.13`, then run `./setup.sh` again |
| `permission denied: ./run.sh` | `chmod +x *.sh scripts/*.sh deploy/scripts/*.sh ci/*.sh` |
| `The frontend did not start (.run/frontend.log)` | `tail -50 .run/frontend.log` shows why. Usually it's the Node.js issue above. |
| `The backend did not start` | `tail -50 .run/backend.log`. Delete `backend/venv` and run `./setup.sh` again if packages look broken. |
| Frontend stages skipped in the local pipeline | Run `./frontend.sh` (or `./setup.sh`) once so `frontend/node_modules` exists |
| Docker build stage skipped | Start Docker Desktop and check that `docker info` works |
| `minikube start` fails with a memory error | Give Docker Desktop more memory (Settings → Resources, 6 GB+) or start smaller: `MINIKUBE_MEMORY=4g MINIKUBE_CPUS=2 deploy/scripts/minikube-up.sh` |
| `ErrImageNeverPull` on the demo pods | The image isn't in the cluster: run `deploy/scripts/k8s-demo.sh up` again (it builds and loads it) |
| `kubectl cannot reach a Kubernetes cluster` | `minikube start` (or `deploy/scripts/minikube-up.sh`), then `kubectl get nodes` |
| Start completely fresh | `./stop.sh && rm -rf backend/venv backend/data frontend/node_modules .tools .env && ./setup.sh` |
