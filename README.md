# ResearchOS

> A full-stack ML Research Management Platform — track datasets, experiments, lineage, and model versions from a Python SDK directly to a live web dashboard.

---

## What is ResearchOS?

ResearchOS is an end-to-end research operations platform built for data scientists and ML researchers. It bridges the gap between your Python environment (notebooks, scripts, VS Code) and a powerful web dashboard — letting you manage datasets with version control, track model training runs automatically, visualize data provenance as a graph, and collaborate with teammates — all in real time.

---

## Core Features

| Feature | Description |
|---|---|
| **Dataset Versioning** | Upload CSV/Parquet/Excel/JSON files, auto-profile rows/cols/quality, deduplicate and auto-version via SHA-256 fingerprints (UI & SDK), detect schema & PCA drift, and compare versions side-by-side |
| **Python Tracking SDK** | Installable `researchos` package & CLI. Non-invasively tracks `pandas` / `polars` / `numpy` loads, `scikit-learn` preprocessing & models, evaluation metrics, plus optional `XGBoost`, `LightGBM`, `TensorFlow/Keras`, `PyTorch`, and `HuggingFace` hooks |
| **Live Experiments Dashboard** | View accuracy, F1, precision, recall across all runs. Filter by status, sort by metric, compare models |
| **Provenance Lineage Graph** | Auto-generates `Dataset → Version → Transform → Experiment → Model` provenance canvas in real time |
| **Research Copilot** | AI assistant for querying your own research history |
| **Projects Workspace** | Organize datasets and experiments into research projects with team collaboration |
| **Settings & Auth** | Scoped, revocable `ros_live_...` SDK API keys, notification preferences, tracking controls, and live storage quota |

---

## Tech Stack

### Frontend
| Layer | Technology |
|---|---|
| Framework | React 19 + Vite 8 |
| Auth | Supabase Auth (JWT) |
| Styling | Vanilla CSS (custom design system) |
| Charts | Custom SVG (no charting library) |
| State | React useState / useEffect with 3-5s live polling |

### Backend
| Layer | Technology |
|---|---|
| API Server | FastAPI (Python) |
| Database | Supabase PostgreSQL with Row Level Security (RLS) |
| Auth Validation | Supabase JWT verification |
| Primary Storage | Local MinIO (S3-compatible, localhost:9000) |
| Fallback Storage | Supabase Cloud Storage (bucket: datasets) |
| Local Cache | Backend/storage/datasets/ (fast Pandas reading) |
| ML Analysis | Pandas, scikit-learn, NumPy, SciPy |

---

## Project Structure

```
ResearchOS/
├── Frontend/               # React + Vite web application
│   ├── src/
│   │   ├── pages/          # All page components (one per feature)
│   │   ├── components/     # Shared UI components (Sidebar, TopBar, Logo)
│   │   ├── context/        # AuthContext (Supabase session management)
│   │   ├── lib/            # API client + Supabase client
│   │   └── App.jsx         # Root router and navigation state machine
│   ├── .env                # Supabase keys
│   └── package.json
│
├── Backend/                # FastAPI Python server
│   ├── core/               # Auth middleware, DB helpers, config
│   ├── dataset_versioning/ # Upload, profile, version, drift, storage
│   ├── tracking_plugin/    # Python SDK + session ingestion service
│   │   └── sdk/            # Installable `researchos` package, hooks, CLI & Jupyter magic
│   ├── experiments/        # Experiment CRUD router
│   ├── projects/           # Project CRUD router
│   ├── lineage/            # Provenance graph router
│   ├── settings/           # User preferences, SDK API keys + storage quota router
│   ├── storage/            # Local dataset file cache (gitignored)
│   ├── main.py             # FastAPI app entry point
│   ├── requirements.txt    # Python dependencies
│   └── .env                # Supabase + MinIO keys
│
├── pyproject.toml          # Installable `researchos` SDK package & CLI definition
├── supabase_schema.sql     # Full database schema with RLS policies
├── Implementation Plans/   # Original feature planning documents
└── README.md
```

---

## Prerequisites

- **Node.js** >= 18
- **Python** >= 3.10
- **Supabase account** (free tier works) — https://supabase.com
- **MinIO** (optional, for local S3 storage) — https://min.io

---

## Full Setup Guide

### Step 1 — Clone the Repository

```bash
git clone https://github.com/your-username/ResearchOS.git
cd ResearchOS
```

### Step 2 — Supabase Database Setup

1. Go to https://supabase.com and create a new project
2. Open **SQL Editor** in your Supabase dashboard
3. Paste the entire contents of `supabase_schema.sql` and click **Run**
4. This creates all tables with Row Level Security:
   - `datasets`, `dataset_versions`, `experiments`, `tracking_sessions`
   - `sdk_tokens`, `lineage_nodes`, `lineage_edges`, `projects`, `activities`

### Step 3 — Configure Environment Variables

**Frontend** — create `Frontend/.env`:
```
VITE_SUPABASE_URL=https://your-project-id.supabase.co
VITE_SUPABASE_ANON_KEY=your-anon-key
VITE_API_BASE_URL=http://localhost:8000
```

**Backend** — create `Backend/.env`:
```
SUPABASE_URL=https://your-project-id.supabase.co
SUPABASE_ANON_KEY=your-anon-key
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key
# Optional: Supabase JWT Secret for minting RLS-scoped JWTs when authenticating ros_live_... SDK keys
SUPABASE_JWT_SECRET=
FRONTEND_URL=http://localhost:8443
```

Get your keys from: Supabase Dashboard → Your Project → Settings → API

### Step 4 — Start the Backend

```bash
cd Backend
python -m venv venv

# Windows
venv\Scripts\activate

# macOS / Linux
source venv/bin/activate

pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

- Backend runs at: http://localhost:8000
- Interactive API docs at: http://localhost:8000/docs

### Step 5 — Start the Frontend

```bash
cd Frontend
npm install
npm run dev
```

Frontend runs at: http://localhost:8443

### Step 6 — (Optional) Start Local MinIO

For local S3-compatible file storage (recommended for large datasets):

```bash
# Using Docker
docker run -p 9000:9000 -p 9001:9001 \
  -e MINIO_ROOT_USER=minioadmin \
  -e MINIO_ROOT_PASSWORD=minioadmin \
  minio/minio server /data --console-address ":9001"
```

MinIO Console: http://localhost:9001

The backend auto-creates the `researchos-datasets` bucket on first upload.
If MinIO is not running, the system automatically falls back to Supabase Cloud Storage.

---

## Dataset Versioning & Python Tracking SDK

### Dataset Versioning
- **Multi-Format Ingestion & Auto-Profiling:** Upload CSV, Parquet, Excel, JSON/JSONL, and NumPy datasets via the web UI or SDK to automatically profile row/column counts, column schemas, missing values, duplicates, and overall quality score.
- **SHA-256 Fingerprinting & Deduplication:** Every dataset file is fingerprinted deterministically using SHA-256. Re-loading or re-uploading an identical file matches the existing version, while modified contents automatically create a new version (`V1`, `V2`, …) and archive the previous active version.
- **PCA Data Drift & Version Comparison:** Compares dataset versions side-by-side (row/column deltas, schema diffs, quality changes) and computes PCA component shifts and reconstruction MSE between versions.
- **Multi-Tier Storage:** Persists dataset versions to local cache (`Backend/storage/datasets/`), MinIO S3 (`researchos-datasets`), or Supabase Cloud Storage (`datasets`).

### How to Use the Python Tracking SDK

#### 1. Install the SDK Package
Activate your Python environment (either your own ML environment or `Backend/venv`) from the **repository root** and install `researchos` in editable mode:

```bash
# Windows (using Backend venv)
Backend\venv\Scripts\activate
pip install -e .

# macOS / Linux
source Backend/venv/bin/activate
pip install -e .
```

Optional extras (if installing into a fresh ML environment):
```bash
pip install -e ".[ml,notebook]"   # pandas, numpy, scikit-learn, ipython
pip install -e ".[dl]"            # PyTorch support
```

> **Note:** If you are installing offline and `pip` complains about `bdist_wheel` / missing `wheel`, ensure `wheel` is installed (`pip install wheel`) and run `pip install --no-build-isolation --no-deps -e .` (do **not** pass `--no-use-pep517` when `pyproject.toml` defines `[build-system]`).

#### 2. Generate & Configure Your SDK API Key
1. Open your ResearchOS dashboard (`http://localhost:8443`) and sign in
2. Go to **Settings** → **Tracking Preferences** → **Python SDK Authentication & API Keys**
3. Click **"+ Generate SDK Key"** and copy your scoped, revocable `ros_live_...` token
4. Save your credentials locally and verify connectivity:
   ```bash
   researchos login --token "ros_live_YOUR_KEY" --api-url "http://localhost:8000"
   researchos doctor
   ```
   *(You can also pass `token=` directly to `ros.init(...)` or set `RESEARCHOS_TOKEN` and `RESEARCHOS_API_URL` environment variables.)*

#### 3. Track Experiments & Datasets Automatically
Once configured, run your normal Python ML script or notebook:

```python
import researchos as ros

# Initialize with your scoped SDK key (or omit token= after `researchos login`)
ros.init(project="My Research Project")

# Normal data science code — automatically captured!
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, f1_score

df = pd.read_csv("research_data.csv")         # Fingerprinted (SHA-256) & profiled
X_train, X_test, y_train, y_test = train_test_split(df[["f1", "f2"]], df["target"])

clf = RandomForestClassifier(n_estimators=100)
clf.fit(X_train, y_train)                     # Hyperparams, duration & dataset link captured
preds = clf.predict(X_test)
accuracy_score(y_test, preds)                 # Evaluation metrics auto-captured
f1_score(y_test, preds)

# Review interactive privacy/consent checklist and sync to the dashboard
ros.stop(interactive=True)
```

#### 4. Additional SDK Capabilities & End-to-End Verification
* **Quick End-to-End Test Script:** Run `python test_datasets/run_realworld_experiment.py` (with Backend and Frontend running) to verify automatic dataset fingerprinting, model training, metrics capture, and lineage syncing.
* **Explicit Scoping & Deep Learning:** Use `with ros.experiment("run-name"):`, `ros.log_metric()`, `ros.log_params()`, `ros.log_dataset()`, `ros.log_epoch()`, and `ros.watch(model)` for custom PyTorch loops.
* **Privacy & Consented File Uploads:** Raw dataset files are never uploaded unless explicitly opted in (`ConsentConfig(upload_dataset_file=True)` or toggling option `1` in `ros.stop(interactive=True)`).
* **Offline Retry Queue:** Confirmed batches that fail when the backend is unreachable are saved in `~/.researchos/queue/`. Check status with `researchos status` and replay with `researchos flush` (or `ros.flush_pending()`).
* **Jupyter Notebooks:** Load `%load_ext researchos.notebook` and use `%researchos start|status|stop|sync` inside Jupyter or Google Colab.
* **Dashboard Inspection:** Open **Tracking SDK** on the web dashboard to switch between sessions, inspect datasets/preprocessing/experiments/models, update consent, or discard sessions. Keys can be revoked anytime from **Settings**.

---

## API Reference

| Endpoint | Method | Description |
|---|---|---|
| `/api/dashboard` | GET | Live stats, recent datasets, experiments, activities |
| `/api/datasets` | GET | All user datasets with quality scores |
| `/api/datasets/upload` | POST | Multipart file upload with auto-profiling |
| `/api/datasets/{id}/compare` | GET | PCA drift comparison between two versions |
| `/api/experiments` | GET/POST | List and create experiment runs |
| `/api/tracking/sessions` | GET | List user tracking sessions |
| `/api/tracking/sessions/{id}` | GET/PATCH/DELETE | Inspect, update status/consent, or discard a session |
| `/api/tracking/sync` | POST | Ingest Python SDK session batch (datasets, preprocessing, experiments, lineage) |
| `/api/tracking/upload-dataset` | POST | Upload explicitly consented dataset file from SDK for versioning & PCA drift |
| `/api/lineage` | GET | Provenance graph nodes and edges |
| `/api/projects` | GET/POST | Research project management |
| `/api/settings` | GET/POST | User preferences and storage quota |
| `/api/settings/sdk-tokens` | GET/POST/DELETE | Generate, list, and revoke scoped `ros_live_...` SDK API keys |
| `/api/me` | GET | Authenticated user profile |

All endpoints accept either `Authorization: Bearer <supabase-jwt-token>` (web UI) or `Authorization: Bearer ros_live_<sdk-key>` (Python SDK; key management requires a web JWT).

---

## License

MIT — Built for academic and research use.
