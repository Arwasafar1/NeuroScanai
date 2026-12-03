(() => {
  const $ = id => document.getElementById(id);
  const fileInput = $('fileInput'), dropzone = $('dropzone');
  const dzEmpty = dropzone.querySelector('.dz-empty'), dzPreview = dropzone.querySelector('.dz-preview');
  const analyzeBtn = $('analyzeBtn');
  let selectedFile = null;
  let lastResult = null;
  let patients = [];

  // ---------- init ----------
  $('scanDate').value = todayISO();
  const params = new URLSearchParams(location.search);
  const presetPatient = params.get('patient');

  api('/api/status').then(s => {
    if (!s.model_loaded) {
      $('modelBanner').hidden = false;
      if (s.error) $('modelBannerText').textContent = s.error + ' — copy best.pt into the models/ folder and restart the server.';
    }
  }).catch(() => {});

  api('/api/patients').then(list => {
    patients = list;
    const opts = list.map(p => `<option value="${p.id}">${esc(p.name)}${p.file_no ? ' · ' + esc(p.file_no) : ''}</option>`).join('');
    $('patientSelect').insertAdjacentHTML('beforeend', opts);
    $('saveLaterSelect').insertAdjacentHTML('beforeend', opts);
    if (presetPatient && list.some(p => String(p.id) === presetPatient)) {
      $('patientSelect').value = presetPatient;
      $('saveOpts').open = true;
    }
  }).catch(() => {});

  // ---------- file handling ----------
  function setFile(f) {
    if (!f) return;
    if (!f.type.startsWith('image/') && !/\.(tif|tiff|bmp)$/i.test(f.name)) {
      toast('Please choose an image file', 'error');
      return;
    }
    if (f.size > 20 * 1024 * 1024) { toast('File too large (max 20 MB)', 'error'); return; }
    selectedFile = f;
    $('previewImg').src = URL.createObjectURL(f);
    $('fileName').textContent = f.name;
    dzEmpty.hidden = true;
    dzPreview.hidden = false;
    analyzeBtn.disabled = false;
  }
  function clearFile() {
    selectedFile = null;
    fileInput.value = '';
    dzEmpty.hidden = false;
    dzPreview.hidden = true;
    analyzeBtn.disabled = true;
  }

  fileInput.addEventListener('change', e => setFile(e.target.files[0]));
  $('clearFile').addEventListener('click', e => { e.preventDefault(); clearFile(); fileInput.click(); });
  ['dragenter', 'dragover'].forEach(ev => dropzone.addEventListener(ev, e => { e.preventDefault(); dropzone.classList.add('drag'); }));
  ['dragleave', 'drop'].forEach(ev => dropzone.addEventListener(ev, e => { e.preventDefault(); dropzone.classList.remove('drag'); }));
  dropzone.addEventListener('drop', e => setFile(e.dataTransfer.files[0]));
  document.addEventListener('paste', e => {
    const item = [...(e.clipboardData?.items || [])].find(i => i.type.startsWith('image/'));
    if (item) setFile(item.getAsFile());
  });

  $('confRange').addEventListener('input', e => ($('confVal').textContent = Number(e.target.value).toFixed(2)));

  // ---------- analyze ----------
  function showState(state) {
    $('resultEmpty').hidden = state !== 'empty';
    $('resultLoading').hidden = state !== 'loading';
    $('result').hidden = state !== 'result';
  }

  function setBusy(b) {
    analyzeBtn.disabled = b || !selectedFile;
    analyzeBtn.querySelector('.btn-text').textContent = b ? 'Analyzing…' : 'Run analysis';
    analyzeBtn.querySelector('.spinner').hidden = !b;
  }

  $('analyzeForm').addEventListener('submit', async e => {
    e.preventDefault();
    if (!selectedFile) return;
    const fd = new FormData();
    fd.append('image', selectedFile);
    fd.append('conf', $('confRange').value);
    const pid = $('patientSelect').value;
    if (pid) {
      fd.append('patient_id', pid);
      fd.append('scan_date', $('scanDate').value || todayISO());
      fd.append('notes', $('notes').value);
    }
    setBusy(true);
    showState('loading');
    if (window.innerWidth < 920) $('resultLoading').scrollIntoView({ behavior: 'smooth' });
    try {
      const r = await api('/api/analyze', { method: 'POST', body: fd });
      lastResult = r;
      render(r);
      showState('result');
    } catch (err) {
      showState('empty');
      if (err.data?.model_missing) $('modelBanner').hidden = false;
      toast(err.message, 'error');
    } finally {
      setBusy(false);
    }
  });

  function render(r) {
    const v = $('verdict');
    v.className = 'verdict ' + (r.has_tumor ? 'positive' : 'negative');
    v.classList.remove('t-glioma', 't-meningioma', 't-pituitary');
    $('typeDesc').hidden = !r.has_tumor;
    $('typeDesc').className = 'type-desc' + (r.has_tumor ? ' t-' + r.tumor_type : '');
    if (r.has_tumor) {
      v.classList.add('t-' + r.tumor_type);
      $('verdictTitle').textContent = `${r.tumor_type_name || typeName(r.tumor_type)} detected`;
      const others = (r.types || []).slice(1).map(t => t.label_name);
      $('verdictSub').textContent = `${r.num_detections} suspicious region${r.num_detections > 1 ? 's' : ''} found` +
        (others.length ? ` · also flagged: ${others.join(', ')}` : '') + '. Review the outlined area below.';
      $('typeDescName').textContent = (r.tumor_type_name || typeName(r.tumor_type)) + ' —';
      $('typeDescText').textContent = r.tumor_type_desc || '';
      $('verdictConf').hidden = false;
      const pct = Math.round(r.confidence * 100);
      $('confPct').textContent = pct + '%';
      requestAnimationFrame(() => ($('confRing').style.strokeDasharray = `${pct} 100`));
    } else {
      $('verdictTitle').textContent = 'No tumor detected';
      $('verdictSub').textContent = `No region exceeded the ${Math.round(r.conf_threshold * 100)}% confidence threshold.`;
      $('verdictConf').hidden = true;
    }

    const bust = '?t=' + Date.now();
    $('imgResult').src = r.result_url + bust;
    $('imgOriginal').src = r.original_url + bust;
    $('cmpOriginal').src = r.original_url + bust;
    $('cmpResult').src = r.result_url + bust;
    $('downloadBtn').href = r.result_url;
    $('downloadBtn').download = 'neuroscan_result.jpg';
    switchView('result');

    $('mType').innerHTML = r.has_tumor ? typeChip(r.tumor_type) : '<span class="text-ok">None</span>';
    $('mCount').textContent = r.num_detections;
    $('mRatio').textContent = r.has_tumor ? fmtPct(r.tumor_ratio) : '0%';
    $('mArea').textContent = r.has_tumor ? `${Math.round(r.tumor_area_px).toLocaleString()} px` : '—';
    $('mLoc').textContent = r.location || '—';

    $('detPanel').hidden = !r.has_tumor;
    $('detBody').innerHTML = r.detections.map((d, i) => `
      <tr>
        <td class="mono">${i + 1}</td>
        <td>${typeChip(d.label)}</td>
        <td class="mono">${(d.confidence * 100).toFixed(1)}%</td>
        <td class="mono">${Math.round(d.area_px).toLocaleString()}</td>
        <td>${esc(d.location)}</td>
      </tr>`).join('');

    if (r.scan_id) {
      const p = patients.find(x => x.id === r.patient_id);
      $('savedNote').innerHTML = `✓ Saved to <a href="/patients/${r.patient_id}">${esc(p ? p.name : 'patient')}</a>`;
      $('savedNote').hidden = false;
      $('saveLater').hidden = true;
    } else {
      $('savedNote').hidden = true;
      $('saveLater').hidden = patients.length === 0;
    }
  }

  // ---------- viewer ----------
  function switchView(view) {
    document.querySelectorAll('.viewer-tabs .tab').forEach(t => t.classList.toggle('active', t.dataset.view === view));
    document.querySelectorAll('.viewer-stage [data-v]').forEach(el => (el.hidden = el.dataset.v !== view));
  }
  document.querySelectorAll('.viewer-tabs .tab').forEach(t => t.addEventListener('click', () => switchView(t.dataset.view)));
  $('cmpRange').addEventListener('input', e => {
    const v = e.target.value;
    $('cmpTop').style.clipPath = `inset(0 ${100 - v}% 0 0)`;
    $('cmpHandle').style.left = v + '%';
  });

  // ---------- actions ----------
  $('saveLaterBtn').addEventListener('click', async () => {
    const pid = $('saveLaterSelect').value;
    if (!pid) { toast('Choose a patient first', 'error'); return; }
    try {
      const r = await api('/api/scans', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...lastResult, patient_id: pid, scan_date: $('scanDate').value || todayISO(), notes: $('notes').value }),
      });
      lastResult.scan_id = r.scan_id;
      lastResult.patient_id = r.patient_id;
      render(lastResult);
      toast('Scan saved to patient record');
    } catch (err) { toast(err.message, 'error'); }
  });

  $('againBtn').addEventListener('click', () => {
    clearFile();
    lastResult = null;
    showState('empty');
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });
})();
