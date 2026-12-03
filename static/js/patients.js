let ALL = [];

function openModal() { document.getElementById('patientModal').hidden = false; document.querySelector('#patientForm [name=name]').focus(); }
function closeModal() { document.getElementById('patientModal').hidden = true; document.getElementById('patientForm').reset(); }

function statusBadge(p) {
  if (!p.scan_count) return '<span class="badge badge-none">No scans</span>';
  return p.last_has_tumor ? typeChip(p.last_tumor_type) : '<span class="badge badge-neg">● Clear</span>';
}

function renderList(list) {
  const box = document.getElementById('patientList');
  document.getElementById('emptyPatients').hidden = ALL.length > 0;
  if (ALL.length && !list.length) {
    box.innerHTML = '<p class="muted" style="padding:14px">No matches.</p>';
    return;
  }
  box.innerHTML = list.map(p => `
    <a class="patient-row" href="/patients/${p.id}">
      <div class="avatar">${esc(initials(p.name))}</div>
      <div>
        <h4>${esc(p.name)}</h4>
        <div class="sub">${[p.file_no && 'MRN ' + esc(p.file_no), p.gender && esc(p.gender), p.birth_year && 'b. ' + p.birth_year].filter(Boolean).join(' · ') || 'No details'}</div>
      </div>
      <div class="sub count">${p.scan_count} scan${p.scan_count === 1 ? '' : 's'}${p.last_scan ? ' · last ' + fmtDate(p.last_scan) : ''}</div>
      ${statusBadge(p)}
    </a>`).join('');
}

async function load() {
  ALL = await api('/api/patients');
  document.getElementById('sPatients').textContent = ALL.length;
  document.getElementById('sScans').textContent = ALL.reduce((a, p) => a + p.scan_count, 0);
  document.getElementById('sPositive').textContent = ALL.filter(p => p.scan_count && p.last_has_tumor).length;
  renderList(ALL);
}

document.getElementById('search').addEventListener('input', e => {
  const q = e.target.value.trim().toLowerCase();
  renderList(ALL.filter(p => p.name.toLowerCase().includes(q) || (p.file_no || '').toLowerCase().includes(q)));
});

document.getElementById('newPatientBtn').addEventListener('click', openModal);
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });
document.getElementById('patientModal').addEventListener('click', e => { if (e.target.id === 'patientModal') closeModal(); });

document.getElementById('patientForm').addEventListener('submit', async e => {
  e.preventDefault();
  const data = Object.fromEntries(new FormData(e.target));
  try {
    const p = await api('/api/patients', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
    closeModal();
    toast(`Patient "${p.name}" created`);
    await load();
  } catch (err) { toast(err.message, 'error'); }
});

load().catch(err => toast(err.message, 'error'));
if (new URLSearchParams(location.search).get('new')) openModal();
