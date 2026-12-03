// Shared helpers
async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  let data = null;
  try { data = await res.json(); } catch (_) { /* non-JSON */ }
  if (!res.ok) {
  const err = new Error(
  (data && data.error) ||
  (res.status === 500
    ? "Full analysis runs on the local version. This online demo is view-only. | التحليل الكامل يعمل على النسخة المحلية، وهذا العرض للاطلاع فقط."
    : `Request failed (${res.status})`)
);
    err.data = data;
    err.status = res.status;
    throw err;
  }
  return data;
}

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

let _toastTimer;
function toast(msg, type = '') {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.className = 'toast show ' + type;
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => (t.className = 'toast'), 3200);
}

function fmtDate(iso) {
  if (!iso) return '—';
  const d = new Date(iso + (iso.length === 10 ? 'T00:00:00' : ''));
  return d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
}

function fmtPct(n, digits = 2) {
  return n == null ? '—' : `${Number(n).toFixed(digits)}%`;
}

function todayISO() {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

function initials(name) {
  return (name || '?').trim().split(/\s+/).slice(0, 2).map(w => w[0]).join('').toUpperCase();
}

// close mobile nav on link click
document.querySelectorAll('.nav-links a').forEach(a =>
  a.addEventListener('click', () => document.body.classList.remove('nav-open')));

// close the user menu when clicking elsewhere
document.addEventListener('click', e => {
  document.querySelectorAll('.user-menu.open').forEach(m => { if (!m.contains(e.target)) m.classList.remove('open'); });
});

// tumor type helpers (class keys from the model: glioma, meningioma, pituitary)
const TUMOR_NAMES = { glioma: 'Glioma', meningioma: 'Meningioma', pituitary: 'Pituitary tumor' };
function typeName(t) { return t ? (TUMOR_NAMES[t] || t.charAt(0).toUpperCase() + t.slice(1)) : ''; }
function typeChip(t) { return t ? `<span class="type-chip t-${esc(t)}">${esc(typeName(t))}</span>` : ''; }

// redirect to login if a session expires mid-use
const _api = api;
api = async function (url, opts) {
  try { return await _api(url, opts); }
  catch (err) {
    if (err.status === 401) location.href = '/login?next=' + encodeURIComponent(location.pathname + location.search);
    throw err;
  }
};
