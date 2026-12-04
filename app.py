"""
NeuroScan AI — Flask backend
Brain MRI tumor detection & classification (YOLOv8: glioma / meningioma / pituitary),
estimated tumor boundary, patient tracking, and doctor accounts (sign up / log in).
"""
import os
import re
import uuid
import sqlite3
import secrets
from functools import wraps
from datetime import datetime, date, timedelta

import cv2
import numpy as np
from flask import (Flask, jsonify, render_template, request, send_from_directory, g,
                   session, redirect, url_for, abort)
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.environ.get("MODEL_PATH", os.path.join(BASE_DIR, "models", "best.pt"))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")          # private: served only to the owning doctor
DB_PATH = os.environ.get("DB_PATH", os.path.join(BASE_DIR, "neuroscan.db"))
ALLOWED_EXT = {"png", "jpg", "jpeg", "bmp", "webp", "tif", "tiff"}

os.makedirs(UPLOAD_DIR, exist_ok=True)


def _secret_key():
    """Use SECRET_KEY env var, otherwise a random key persisted next to the app."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = os.path.join(BASE_DIR, ".secret_key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    return open(path).read().strip()


app = Flask(__name__)
app.config.update(
    MAX_CONTENT_LENGTH=20 * 1024 * 1024,   # 20 MB
    SECRET_KEY=_secret_key(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(days=14),
)

# ---------------------------------------------------------------- tumor classes
TUMOR_INFO = {
    "glioma": {
        "name": "Glioma",
        "color": (80, 70, 255),      # BGR
        "desc": "Tumor arising from glial cells of the brain or spine. Often infiltrative with irregular margins.",
    },
    "meningioma": {
        "name": "Meningioma",
        "color": (0, 190, 255),
        "desc": "Tumor of the meninges (brain lining). Usually extra-axial, well-circumscribed and slow-growing.",
    },
    "pituitary": {
        "name": "Pituitary tumor",
        "color": (255, 110, 170),
        "desc": "Tumor of the pituitary gland in the sellar region at the skull base, typically an adenoma.",
    },
}
DEFAULT_COLOR = (200, 200, 200)


def bgr_hex(c):
    return "#%02x%02x%02x" % (c[2], c[1], c[0])


# ---------------------------------------------------------------- model
_model = None
_model_error = None


def get_model():
    """Lazy-load the YOLO model once. Returns None if weights are missing."""
    global _model, _model_error
    if _model is not None:
        return _model
    if not os.path.exists(MODEL_PATH):
        _model_error = f"Model weights not found at {MODEL_PATH}"
        return None
    try:
        from ultralytics import YOLO
        _model = YOLO(MODEL_PATH)
        _model_error = None
    except Exception as e:  # noqa: BLE001
        _model_error = f"Failed to load model: {e}"
        _model = None
    return _model


# ---------------------------------------------------------------- database
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    con = sqlite3.connect(DB_PATH)
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS doctors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            specialty TEXT,
            hospital TEXT,
            license_no TEXT,
            created_at TEXT NOT NULL,
            last_login TEXT
        );
        CREATE TABLE IF NOT EXISTS patients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doctor_id INTEGER REFERENCES doctors(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            file_no TEXT,
            gender TEXT,
            birth_year INTEGER,
            notes TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS scans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER REFERENCES patients(id) ON DELETE CASCADE,
            scan_date TEXT NOT NULL,
            original_img TEXT NOT NULL,
            result_img TEXT NOT NULL,
            has_tumor INTEGER NOT NULL,
            tumor_type TEXT,
            confidence REAL,
            num_detections INTEGER,
            tumor_area_px REAL,
            brain_area_px REAL,
            tumor_ratio REAL,
            location TEXT,
            notes TEXT,
            created_at TEXT NOT NULL
        );
        """
    )
    # migrate a database created by the earlier version (no doctor_id column)
    cols = [r[1] for r in con.execute("PRAGMA table_info(patients)")]
    if "doctor_id" not in cols:
        con.execute("ALTER TABLE patients ADD COLUMN doctor_id INTEGER REFERENCES doctors(id)")
    con.commit()
    con.close()


# ---------------------------------------------------------------- auth
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def current_doctor():
    if "doctor" in g:
        return g.doctor
    did = session.get("doctor_id")
    g.doctor = None
    if did:
        row = get_db().execute(
            "SELECT id, full_name, email, specialty, hospital, license_no, created_at FROM doctors WHERE id=?",
            (did,)).fetchone()
        if row:
            g.doctor = dict(row)
        else:
            session.clear()
    return g.doctor


@app.context_processor
def inject_doctor():
    return {"doctor": current_doctor()}


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if current_doctor() is None:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Please log in", "auth_required": True}), 401
            return redirect(url_for("login_page", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapper


def safe_next(url):
    """Only allow redirects to local paths."""
    if url and url.startswith("/") and not url.startswith("//"):
        return url
    return url_for("analyze_page")


def first_name(full_name):
    parts = (full_name or "").replace("Dr.", "").replace("Dr ", "").split()
    return parts[0] if parts else "Doctor"


app.jinja_env.filters["first_name"] = first_name


@app.route("/signup", methods=["GET", "POST"])
def signup_page():
    if current_doctor():
        return redirect(url_for("analyze_page"))
    form, error = {}, None
    if request.method == "POST":
        form = {k: (request.form.get(k) or "").strip() for k in
                ("full_name", "email", "specialty", "hospital", "license_no")}
        form["email"] = form["email"].lower()
        pw, pw2 = request.form.get("password") or "", request.form.get("password2") or ""
        if len(form["full_name"]) < 3:
            error = "Please enter your full name."
        elif not EMAIL_RE.match(form["email"]):
            error = "Please enter a valid email address."
        elif len(pw) < 8 or not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
            error = "Password must be at least 8 characters and include letters and numbers."
        elif pw != pw2:
            error = "Passwords do not match."
        elif not request.form.get("agree"):
            error = "Please confirm you are a licensed healthcare professional."
        else:
            db = get_db()
            if db.execute("SELECT 1 FROM doctors WHERE email=?", (form["email"],)).fetchone():
                error = "An account with this email already exists. Log in instead."
            else:
                now = datetime.now().isoformat(timespec="seconds")
                cur = db.execute(
                    """INSERT INTO doctors (full_name, email, password_hash, specialty, hospital, license_no,
                       created_at, last_login) VALUES (?,?,?,?,?,?,?,?)""",
                    (form["full_name"], form["email"], generate_password_hash(pw), form["specialty"],
                     form["hospital"], form["license_no"], now, now))
                db.commit()
                session.clear()
                session.permanent = True
                session["doctor_id"] = cur.lastrowid
                return redirect(safe_next(request.args.get("next")))
    return render_template("signup.html", active="signup", form=form, error=error, auth_page=True)


@app.route("/login", methods=["GET", "POST"])
def login_page():
    if current_doctor():
        return redirect(safe_next(request.args.get("next")))
    error, email = None, ""
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        pw = request.form.get("password") or ""
        db = get_db()
        row = db.execute("SELECT id, password_hash FROM doctors WHERE email=?", (email,)).fetchone()
        if not row or not check_password_hash(row["password_hash"], pw):
            error = "Incorrect email or password."
        else:
            db.execute("UPDATE doctors SET last_login=? WHERE id=?",
                       (datetime.now().isoformat(timespec="seconds"), row["id"]))
            db.commit()
            session.clear()
            session.permanent = bool(request.form.get("remember"))
            session["doctor_id"] = row["id"]
            return redirect(safe_next(request.args.get("next")))
    return render_template("login.html", active="login", error=error, email=email, auth_page=True)


@app.route("/logout", methods=["POST", "GET"])
def logout():
    session.clear()
    return redirect(url_for("landing"))


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile_page():
    doc = current_doctor()
    msg, error = None, None
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "details":
            name = (request.form.get("full_name") or "").strip()
            if len(name) < 3:
                error = "Please enter your full name."
            else:
                db.execute("UPDATE doctors SET full_name=?, specialty=?, hospital=?, license_no=? WHERE id=?",
                           (name, (request.form.get("specialty") or "").strip(),
                            (request.form.get("hospital") or "").strip(),
                            (request.form.get("license_no") or "").strip(), doc["id"]))
                db.commit()
                msg = "Profile updated."
        elif action == "password":
            row = db.execute("SELECT password_hash FROM doctors WHERE id=?", (doc["id"],)).fetchone()
            new = request.form.get("new_password") or ""
            if not check_password_hash(row["password_hash"], request.form.get("current_password") or ""):
                error = "Current password is incorrect."
            elif len(new) < 8 or not re.search(r"[A-Za-z]", new) or not re.search(r"\d", new):
                error = "New password must be at least 8 characters and include letters and numbers."
            elif new != request.form.get("new_password2"):
                error = "New passwords do not match."
            else:
                db.execute("UPDATE doctors SET password_hash=? WHERE id=?", (generate_password_hash(new), doc["id"]))
                db.commit()
                msg = "Password changed."
        g.pop("doctor", None)
        doc = current_doctor()
    stats = db.execute(
        """SELECT COUNT(DISTINCT p.id) AS patients, COUNT(s.id) AS scans,
                  COALESCE(SUM(s.has_tumor), 0) AS positive
           FROM patients p LEFT JOIN scans s ON s.patient_id=p.id WHERE p.doctor_id=?""",
        (doc["id"],)).fetchone()
    return render_template("profile.html", active="profile", msg=msg, error=error, stats=dict(stats))


# ---------------------------------------------------------------- image analysis helpers
def allowed_file(name):
    return "." in name and name.rsplit(".", 1)[1].lower() in ALLOWED_EXT


def brain_mask_area(gray):
    """Estimate brain/head area so tumor size can be compared across scans of different scale."""
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    _, th = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    contours, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return float(gray.shape[0] * gray.shape[1])
    c = max(contours, key=cv2.contourArea)
    area = cv2.contourArea(cv2.convexHull(c))
    return float(area) if area > 0.1 * gray.size else float(gray.size)


def estimate_boundary(gray, box):
    """
    Estimate the tumor outline inside a detection box.
    Otsu threshold + morphology, keeps the blob nearest the box centre.
    Falls back to an inscribed ellipse when the result is not plausible.
    """
    x1, y1, x2, y2 = box
    h, w = gray.shape
    pad = 4
    x1p, y1p = max(0, x1 - pad), max(0, y1 - pad)
    x2p, y2p = min(w, x2 + pad), min(h, y2 + pad)
    roi = gray[y1p:y2p, x1p:x2p]
    box_area = max(1, (x2 - x1) * (y2 - y1))

    contour = None
    if roi.size > 0 and roi.shape[0] > 6 and roi.shape[1] > 6:
        blur = cv2.GaussianBlur(roi, (5, 5), 0)
        cy, cx = roi.shape[0] / 2, roi.shape[1] / 2

        def score(c):
            m = cv2.moments(c)
            if m["m00"] == 0:
                return -1
            dx = m["m10"] / m["m00"] - cx
            dy = m["m01"] / m["m00"] - cy
            return cv2.contourArea(c) / (1 + (dx * dx + dy * dy) ** 0.5)

        best = None
        for mode in (cv2.THRESH_BINARY, cv2.THRESH_BINARY_INV):
            _, th = cv2.threshold(blur, 0, 255, mode + cv2.THRESH_OTSU)
            th = cv2.morphologyEx(th, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
            th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
            cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if not cnts:
                continue
            c = max(cnts, key=score)
            a = cv2.contourArea(c)
            if 0.15 * box_area <= a <= 0.95 * box_area:
                if best is None or score(c) > best[1]:
                    best = (c, score(c))
        if best is not None:
            contour = best[0] + np.array([[x1p, y1p]])

    if contour is None:  # ellipse fallback
        center = (int((x1 + x2) / 2), int((y1 + y2) / 2))
        axes = (max(1, int((x2 - x1) / 2)), max(1, int((y2 - y1) / 2)))
        contour = cv2.ellipse2Poly(center, axes, 0, 0, 360, 5).reshape(-1, 1, 2)

    return contour.astype(np.int32), float(cv2.contourArea(contour))


def describe_location(box, w, h):
    cx = (box[0] + box[2]) / 2
    cy = (box[1] + box[3]) / 2
    side = "Left" if cx < w / 2 else "Right"  # image-left
    vert = "upper" if cy < h / 3 else "middle" if cy < 2 * h / 3 else "lower"
    return f"{side} side, {vert} region"


def run_analysis(img_path, conf):
    model = get_model()
    if model is None:
        raise RuntimeError(_model_error or "Model not loaded")

    img = cv2.imread(img_path)
    if img is None:
        raise ValueError("Could not read image")
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape

    res = model.predict(img, conf=conf, verbose=False)[0]
    names = res.names
    detections, contours = [], []
    overlay = img.copy()
    out = img.copy()

    for b in res.boxes:
        x1, y1, x2, y2 = [int(v) for v in b.xyxy[0].tolist()]
        score = float(b.conf[0])
        cls = int(b.cls[0])
        key = str(names.get(cls, cls) if isinstance(names, dict) else names[cls]).lower()
        info = TUMOR_INFO.get(key, {"name": key.title(), "color": DEFAULT_COLOR, "desc": ""})
        contour, area = estimate_boundary(gray, (x1, y1, x2, y2))
        cv2.drawContours(overlay, [contour], -1, info["color"], thickness=-1)
        contours.append(contour)
        detections.append({
            "box": [x1, y1, x2, y2],
            "confidence": round(score, 4),
            "label": key,
            "label_name": info["name"],
            "area_px": round(area, 1),
            "location": describe_location((x1, y1, x2, y2), w, h),
            "color": bgr_hex(info["color"]),
        })

    if detections:
        out = cv2.addWeighted(overlay, 0.35, img, 0.65, 0)
        thick = max(2, int(round(min(w, h) / 220)))
        for i, d in enumerate(detections):
            color = TUMOR_INFO.get(d["label"], {"color": DEFAULT_COLOR})["color"]
            x1, y1, x2, y2 = d["box"]
            cv2.drawContours(out, [contours[i]], -1, color, thick)
            cv2.rectangle(out, (x1, y1), (x2, y2), (255, 255, 255), 1, cv2.LINE_AA)
            txt = f"{d['label']} {d['confidence'] * 100:.0f}%"
            fs = max(0.45, min(w, h) / 900)
            (tw, th), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, fs, 1)
            ty = y1 - 6 if y1 - th - 10 > 0 else y2 + th + 8
            cv2.rectangle(out, (x1, ty - th - 6), (x1 + tw + 8, ty + 4), color, -1)
            txt_color = (20, 20, 20) if sum(color) > 450 else (255, 255, 255)
            cv2.putText(out, txt, (x1 + 4, ty), cv2.FONT_HERSHEY_SIMPLEX, fs, txt_color, 1, cv2.LINE_AA)

    brain_area = brain_mask_area(gray)
    tumor_area = sum(d["area_px"] for d in detections)
    ratio = (tumor_area / brain_area * 100) if brain_area else 0.0
    top = max(detections, key=lambda d: d["confidence"]) if detections else None
    top_info = TUMOR_INFO.get(top["label"], {}) if top else {}

    # per-class summary (highest confidence for each detected type)
    by_type = {}
    for d in detections:
        if d["label"] not in by_type or d["confidence"] > by_type[d["label"]]["confidence"]:
            by_type[d["label"]] = {"label": d["label"], "label_name": d["label_name"],
                                   "confidence": d["confidence"], "color": d["color"]}

    return out, {
        "has_tumor": bool(detections),
        "num_detections": len(detections),
        "detections": detections,
        "types": sorted(by_type.values(), key=lambda x: -x["confidence"]),
        "tumor_type": top["label"] if top else None,
        "tumor_type_name": top["label_name"] if top else None,
        "tumor_type_desc": top_info.get("desc") if top else None,
        "tumor_color": top["color"] if top else None,
        "confidence": top["confidence"] if top else None,
        "tumor_area_px": round(tumor_area, 1),
        "brain_area_px": round(brain_area, 1),
        "tumor_ratio": round(ratio, 3),
        "location": top["location"] if top else None,
        "image_size": [w, h],
    }


def row_to_dict(r):
    return {k: r[k] for k in r.keys()} if r else None


def type_name(t):
    return TUMOR_INFO.get(t, {}).get("name", t.title() if t else None)


def scan_public(r):
    d = row_to_dict(r)
    d["original_url"] = f"/uploads/{d['original_img']}"
    d["result_url"] = f"/uploads/{d['result_img']}"
    d["has_tumor"] = bool(d["has_tumor"])
    d["tumor_type_name"] = type_name(d["tumor_type"]) if d["has_tumor"] else None
    return d


def file_prefix(doctor_id):
    return f"d{doctor_id}_"


def owned_patient(pid):
    """Return the patient row if it belongs to the logged-in doctor, else None."""
    return get_db().execute("SELECT * FROM patients WHERE id=? AND doctor_id=?",
                            (pid, current_doctor()["id"])).fetchone()


def owned_scan(sid):
    return get_db().execute(
        "SELECT s.* FROM scans s JOIN patients p ON p.id=s.patient_id WHERE s.id=? AND p.doctor_id=?",
        (sid, current_doctor()["id"])).fetchone()


# ---------------------------------------------------------------- pages
@app.route("/")
def landing():
    return render_template("index.html", active="home")


@app.route("/analyze")
@login_required
def analyze_page():
    return render_template("analyze.html", active="analyze")


@app.route("/patients")
@login_required
def patients_page():
    return render_template("patients.html", active="patients")


@app.route("/patients/<int:pid>")
@login_required
def patient_detail_page(pid):
    if not owned_patient(pid):
        abort(404)
    return render_template("patient.html", active="patients", pid=pid)


@app.route("/about")
def about_page():
    return render_template("about.html", active="about")


@app.route("/uploads/<path:fn>")
@login_required
def uploaded_file(fn):
    # every image file name starts with the owning doctor's id
    if os.path.basename(fn) != fn or not fn.startswith(file_prefix(current_doctor()["id"])):
        abort(404)
    return send_from_directory(UPLOAD_DIR, fn)


# ---------------------------------------------------------------- API
@app.get("/api/status")
def api_status():
    m = get_model()
    names = None
    if m is not None:
        n = m.names
        names = list(n.values()) if isinstance(n, dict) else list(n)
    return jsonify({
        "model_loaded": m is not None,
        "model_path": os.path.relpath(MODEL_PATH, BASE_DIR),
        "classes": names,
        "error": None if m is not None else _model_error,
    })


def insert_scan(db, pid, scan_date, orig, res, r, notes):
    cur = db.execute(
        """INSERT INTO scans (patient_id, scan_date, original_img, result_img, has_tumor, tumor_type,
           confidence, num_detections, tumor_area_px, brain_area_px, tumor_ratio, location, notes, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (pid, scan_date, orig, res, int(bool(r.get("has_tumor"))), r.get("tumor_type"), r.get("confidence"),
         r.get("num_detections", 0), r.get("tumor_area_px", 0), r.get("brain_area_px", 0),
         r.get("tumor_ratio", 0), r.get("location"), notes or "", datetime.now().isoformat(timespec="seconds")),
    )
    db.commit()
    return cur.lastrowid


def valid_date(s):
    try:
        return date.fromisoformat(s).isoformat()
    except (TypeError, ValueError):
        return date.today().isoformat()


@app.post("/api/analyze")
@login_required
def api_analyze():
        if os.environ.get("DEMO_MODE") == "1":
        return jsonify({
            "error": "Full analysis runs on the local version. This online demo is view-only. | التحليل الكامل يعمل على النسخة المحلية، وهذا العرض للاطلاع فقط."
        }), 503    f = request.files.get("image")
    if not f or f.filename == "":
        return jsonify({"error": "No image uploaded"}), 400
    if not allowed_file(f.filename):
        return jsonify({"error": "Unsupported file type. Use PNG, JPG, BMP, WEBP or TIFF."}), 400

    pid = request.form.get("patient_id")
    if pid and not owned_patient(pid):
        return jsonify({"error": "Patient not found"}), 404

    try:
        conf = float(request.form.get("conf", 0.25))
    except ValueError:
        conf = 0.25
    conf = min(max(conf, 0.05), 0.95)

    ext = f.filename.rsplit(".", 1)[1].lower()
    uid = file_prefix(current_doctor()["id"]) + uuid.uuid4().hex[:12]
    orig_name, res_name = f"{uid}_orig.{ext}", f"{uid}_result.jpg"
    orig_path = os.path.join(UPLOAD_DIR, orig_name)
    f.save(orig_path)

    try:
        out_img, result = run_analysis(orig_path, conf)
    except RuntimeError as e:
        os.remove(orig_path)
        return jsonify({"error": str(e), "model_missing": True}), 503
    except ValueError as e:
        os.remove(orig_path)
        return jsonify({"error": str(e)}), 400

    cv2.imwrite(os.path.join(UPLOAD_DIR, res_name), out_img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    result.update({
        "original_url": f"/uploads/{orig_name}",
        "result_url": f"/uploads/{res_name}",
        "original_img": orig_name,
        "result_img": res_name,
        "conf_threshold": conf,
        "scan_id": None,
    })

    if pid:
        result["scan_id"] = insert_scan(get_db(), pid, valid_date(request.form.get("scan_date")),
                                        orig_name, res_name, result, request.form.get("notes"))
        result["patient_id"] = int(pid)
    return jsonify(result)


@app.post("/api/scans")
@login_required
def api_save_scan():
    """Save an already-analyzed image to a patient record."""
    d = request.get_json(silent=True) or {}
    pid = d.get("patient_id")
    if not pid or not owned_patient(pid):
        return jsonify({"error": "Patient not found"}), 404
    orig, res = d.get("original_img", ""), d.get("result_img", "")
    prefix = file_prefix(current_doctor()["id"])
    for fn in (orig, res):
        if (not fn or os.path.basename(fn) != fn or not fn.startswith(prefix)
                or not os.path.exists(os.path.join(UPLOAD_DIR, fn))):
            return jsonify({"error": "Analysis files not found — please re-run the analysis"}), 400
    sid = insert_scan(get_db(), pid, valid_date(d.get("scan_date")), orig, res, d, d.get("notes"))
    return jsonify({"scan_id": sid, "patient_id": int(pid)}), 201


@app.get("/api/patients")
@login_required
def api_patients():
    rows = get_db().execute(
        """SELECT p.*,
                  COUNT(s.id) AS scan_count,
                  MAX(s.scan_date) AS last_scan,
                  (SELECT s2.has_tumor FROM scans s2 WHERE s2.patient_id=p.id
                   ORDER BY s2.scan_date DESC, s2.id DESC LIMIT 1) AS last_has_tumor,
                  (SELECT s3.tumor_type FROM scans s3 WHERE s3.patient_id=p.id
                   ORDER BY s3.scan_date DESC, s3.id DESC LIMIT 1) AS last_tumor_type
           FROM patients p LEFT JOIN scans s ON s.patient_id = p.id
           WHERE p.doctor_id = ?
           GROUP BY p.id ORDER BY p.created_at DESC""",
        (current_doctor()["id"],)).fetchall()
    out = []
    for r in rows:
        d = row_to_dict(r)
        d["last_tumor_type_name"] = type_name(d["last_tumor_type"]) if d["last_has_tumor"] else None
        out.append(d)
    return jsonify(out)


@app.post("/api/patients")
@login_required
def api_create_patient():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Patient name is required"}), 400
    by = data.get("birth_year")
    try:
        by = int(by) if by not in (None, "") else None
    except ValueError:
        by = None
    db = get_db()
    cur = db.execute(
        """INSERT INTO patients (doctor_id, name, file_no, gender, birth_year, notes, created_at)
           VALUES (?,?,?,?,?,?,?)""",
        (current_doctor()["id"], name, data.get("file_no", ""), data.get("gender", ""), by,
         data.get("notes", ""), datetime.now().isoformat(timespec="seconds")),
    )
    db.commit()
    return jsonify(row_to_dict(db.execute("SELECT * FROM patients WHERE id=?", (cur.lastrowid,)).fetchone())), 201


@app.get("/api/patients/<int:pid>")
@login_required
def api_patient(pid):
    p = owned_patient(pid)
    if not p:
        return jsonify({"error": "Patient not found"}), 404
    scans = get_db().execute(
        "SELECT * FROM scans WHERE patient_id=? ORDER BY scan_date ASC, id ASC", (pid,)).fetchall()
    return jsonify({"patient": row_to_dict(p), "scans": [scan_public(s) for s in scans]})


def _remove_files(*names):
    for fn in names:
        try:
            os.remove(os.path.join(UPLOAD_DIR, fn))
        except OSError:
            pass


@app.delete("/api/patients/<int:pid>")
@login_required
def api_delete_patient(pid):
    if not owned_patient(pid):
        return jsonify({"error": "Patient not found"}), 404
    db = get_db()
    for s in db.execute("SELECT original_img, result_img FROM scans WHERE patient_id=?", (pid,)).fetchall():
        _remove_files(s["original_img"], s["result_img"])
    db.execute("DELETE FROM patients WHERE id=?", (pid,))
    db.commit()
    return jsonify({"ok": True})


@app.delete("/api/scans/<int:sid>")
@login_required
def api_delete_scan(sid):
    s = owned_scan(sid)
    if not s:
        return jsonify({"error": "Scan not found"}), 404
    _remove_files(s["original_img"], s["result_img"])
    db = get_db()
    db.execute("DELETE FROM scans WHERE id=?", (sid,))
    db.commit()
    return jsonify({"ok": True})


@app.get("/api/compare")
@login_required
def api_compare():
    """Compare two scans: growth % based on tumor-to-brain area ratio."""
    sa, sb = owned_scan(request.args.get("a", type=int)), owned_scan(request.args.get("b", type=int))
    if not sa or not sb:
        return jsonify({"error": "Scan not found"}), 404
    if sa["scan_date"] > sb["scan_date"]:
        sa, sb = sb, sa
    ra, rb = sa["tumor_ratio"] or 0, sb["tumor_ratio"] or 0
    days = (date.fromisoformat(sb["scan_date"]) - date.fromisoformat(sa["scan_date"])).days

    if ra == 0 and rb == 0:
        status, change = "no_tumor", 0.0
    elif ra == 0:
        status, change = "new", None
    elif rb == 0:
        status, change = "resolved", -100.0
    else:
        change = (rb - ra) / ra * 100
        status = "growth" if change > 5 else "shrinkage" if change < -5 else "stable"

    type_changed = bool(sa["has_tumor"] and sb["has_tumor"] and sa["tumor_type"] != sb["tumor_type"])
    return jsonify({
        "before": scan_public(sa),
        "after": scan_public(sb),
        "days_between": days,
        "change_pct": round(change, 2) if change is not None else None,
        "status": status,
        "type_changed": type_changed,
    })


@app.errorhandler(413)
def too_large(_e):
    return jsonify({"error": "File too large (max 20 MB)"}), 413


@app.errorhandler(404)
def not_found(_e):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Not found"}), 404
    return render_template("404.html"), 404


@app.route("/favicon.ico")
def favicon():
    return send_from_directory(os.path.join(BASE_DIR, "static"), "favicon.svg", mimetype="image/svg+xml")


init_db()

if __name__ == "__main__":
    get_model()
    print("Model:", "loaded " + str(list(_model.names.values())) if _model else _model_error)
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
