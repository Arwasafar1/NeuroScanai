# NeuroScan AI

AI-assisted brain MRI analysis web app — tumor detection and classification (YOLOv8: **glioma, meningioma, pituitary**), boundary outlining, patient follow-up tracking, and doctor accounts.

**Stack:** Python (Flask) · Ultralytics YOLOv8 · OpenCV · SQLite · Werkzeug password hashing · HTML · CSS · JavaScript · Chart.js

## Pages

| Route | Page |
|---|---|
| `/` | Landing page (public) |
| `/signup` | Doctor sign up — name, email, specialty, license no., hospital, password |
| `/login` | Doctor login (with "keep me logged in") |
| `/profile` | Edit doctor details, change password, log out |
| `/analyze` | Upload MRI → verdict + tumor type (glioma / meningioma / pituitary), outlined image, confidence, size, location; save to patient |
| `/patients` | Patient records list + create patient |
| `/patients/<id>` | Patient file: growth chart, scan timeline, compare two scans (growth / shrinkage %) |
| `/about` | Model info, per-class performance, pipeline, limitations (public) |

Analyze, Patients and Profile require login. Each doctor sees only their own patients, scans and images.

## 1. Model

The trained 3-class model is already included at `models/best.pt`
(YOLOv8s, 100 epochs, classes `glioma`, `meningioma`, `pituitary`, validation mAP@50 = 0.939).

To swap in a newer model, replace `models/best.pt` (or set `MODEL_PATH=/path/to/best.pt`) and restart.

## 2. Install & run

```bash
cd neuroscan-ai
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open http://localhost:5000, click **Sign up** to create a doctor account, then analyze a scan.

For deployment set a fixed secret key: `SECRET_KEY=<long random string> python app.py`
(otherwise one is generated and stored in `.secret_key`).

## How the results are computed

- **Classification** — YOLOv8 detections. The highest-confidence detection gives the tumor type (glioma / meningioma / pituitary). No detection above the confidence threshold → "No tumor detected".
- **Boundary** — inside each detection box, Otsu threshold + morphology isolates the lesion and draws its contour (ellipse fallback when contrast is low). This is an estimate, not a trained segmentation model.
- **Size** — tumor area ÷ brain area (%), so scans at different resolutions can be compared.
- **Tracking** — change between two scans = (later ratio − earlier ratio) ÷ earlier ratio. Within ±5% is "stable".

## Project structure

```
neuroscan-ai/
├── app.py                # Flask app: pages + REST API + inference
├── requirements.txt
├── models/best.pt        # trained 3-class YOLOv8 weights (included)
├── neuroscan.db          # SQLite (doctors, patients, scans), created automatically
├── uploads/              # original + annotated images (private, served only to the owning doctor)
├── templates/            # base, index, login, signup, profile, analyze, patients, patient, about, 404
└── static/
    ├── css/style.css
    └── js/               # common, auth, analyze, patients, patient
```

## API

| Method | Endpoint | Purpose |
|---|---|---|
| GET/POST | `/signup`, `/login` | Doctor account forms |
| POST | `/logout` | End session |
| GET | `/api/status` | Model loaded? classes |
| POST | `/api/analyze` | form-data: `image`, `conf`, optional `patient_id`, `scan_date`, `notes` |
| POST | `/api/scans` | Save an analyzed result to a patient |
| GET/POST | `/api/patients` | List / create patients |
| GET/DELETE | `/api/patients/<id>` | Patient + scans / delete |
| DELETE | `/api/scans/<id>` | Delete a scan |
| GET | `/api/compare?a=<id>&b=<id>` | Growth/shrinkage between two scans |

All `/api/*` endpoints except `/api/status` require a logged-in doctor (401 otherwise).

> Research and educational use only. Results must be reviewed by a qualified radiologist.
