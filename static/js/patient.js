(() => {
  const $ = id => document.getElementById(id);
  const pid = $('patientRoot').dataset.pid;
  let chart = null;
  let scans = [];

  const STATUS_TEXT = {
    growth: 'Growth', shrinkage: 'Shrinkage', stable: 'Stable',
    new: 'New tumor appeared', resolved: 'Tumor no longer detected', no_tumor: 'No tumor in either scan',
  };

  function daysBetween(a, b) { return Math.round((new Date(b) - new Date(a)) / 86400000); }
  function periodText(d) {
    if (d < 1) return 'Same day';
    if (d < 60) return `${d} days`;
    if (d < 730) return `${Math.round(d / 30)} months`;
    return `${(d / 365).toFixed(1)} years`;
  }
  function changeText(a, b) {
    const ra = a.tumor_ratio || 0, rb = b.tumor_ratio || 0;
    if (!ra && !rb) return { txt: '0%', cls: '' };
    if (!ra) return { txt: 'New', cls: 'text-danger' };
    if (!rb) return { txt: '−100%', cls: 'text-ok' };
    const c = (rb - ra) / ra * 100;
    return { txt: `${c > 0 ? '+' : ''}${c.toFixed(1)}%`, cls: c > 5 ? 'text-danger' : c < -5 ? 'text-ok' : '' };
  }

  async function load() {
    let data;
    try { data = await api(`/api/patients/${pid}`); }
    catch (err) { $('pName').textContent = 'Patient not found'; toast(err.message, 'error'); return; }
    const p = data.patient;
    scans = data.scans;
    document.title = `${p.name} — NeuroScan AI`;
    $('pName').textContent = p.name;
    $('pMeta').textContent = [p.file_no && 'MRN ' + p.file_no, p.gender, p.birth_year && 'Born ' + p.birth_year, 'Created ' + fmtDate(p.created_at.slice(0, 10))].filter(Boolean).join(' · ');

    $('sCount').textContent = scans.length;
    const has = scans.length > 0;
    $('noScans').hidden = has;
    $('chartPanel').hidden = !has;
    $('comparePanel').hidden = scans.length < 2;

    if (has) {
      const last = scans[scans.length - 1];
      $('sLatest').innerHTML = last.has_tumor ? typeChip(last.tumor_type) : '<span class="text-ok">Clear</span>';
      if (scans.length > 1) {
        const c = changeText(scans[0], last);
        $('sChange').innerHTML = `<span class="${c.cls}">${c.txt}</span>`;
        $('sPeriod').textContent = periodText(daysBetween(scans[0].scan_date, last.scan_date));
      } else {
        $('sChange').textContent = '—';
        $('sPeriod').textContent = '1 scan';
      }
    } else {
      ['sLatest', 'sChange', 'sPeriod'].forEach(id => ($(id).textContent = '—'));
    }

    renderTimeline();
    renderChart();
    fillCompare();
  }

  function renderTimeline() {
    $('timeline').innerHTML = [...scans].reverse().map(s => `
      <div class="scan-card">
        <img src="${s.result_url}" alt="Scan ${esc(s.scan_date)}" data-full="${s.result_url}" loading="lazy">
        <div class="scan-card-body">
          <div class="scan-card-top">
            <span class="date">${fmtDate(s.scan_date)}</span>
            ${s.has_tumor ? typeChip(s.tumor_type) : '<span class="badge badge-neg">Clear</span>'}
          </div>
          <dl>
            <dt>Confidence</dt><dd class="mono">${s.confidence != null ? (s.confidence * 100).toFixed(1) + '%' : '—'}</dd>
            <dt>Tumor / brain</dt><dd class="mono">${fmtPct(s.tumor_ratio)}</dd>
            <dt>Regions</dt><dd class="mono">${s.num_detections}</dd>
            ${s.location ? `<dt>Location</dt><dd>${esc(s.location)}</dd>` : ''}
          </dl>
          ${s.notes ? `<p class="notes">${esc(s.notes)}</p>` : ''}
          <div class="scan-card-actions"><button class="link-btn small" data-del="${s.id}" style="color:var(--muted)">Delete</button></div>
        </div>
      </div>`).join('');

    $('timeline').querySelectorAll('img').forEach(img => img.addEventListener('click', () => {
      $('imgModalSrc').src = img.dataset.full;
      $('imgModal').hidden = false;
    }));
    $('timeline').querySelectorAll('[data-del]').forEach(b => b.addEventListener('click', async () => {
      if (!confirm('Delete this scan permanently?')) return;
      try { await api(`/api/scans/${b.dataset.del}`, { method: 'DELETE' }); toast('Scan deleted'); load(); }
      catch (err) { toast(err.message, 'error'); }
    }));
  }

  function renderChart() {
    if (!scans.length || typeof Chart === 'undefined') return;
    const css = getComputedStyle(document.documentElement);
    const accent = css.getPropertyValue('--accent').trim();
    const muted = css.getPropertyValue('--muted').trim();
    const line = css.getPropertyValue('--line').trim();
    const danger = css.getPropertyValue('--danger').trim();
    const ok = css.getPropertyValue('--ok').trim();

    const cfg = {
      type: 'line',
      data: {
        labels: scans.map(s => fmtDate(s.scan_date)),
        datasets: [{
          label: 'Tumor / brain area',
          data: scans.map(s => s.tumor_ratio || 0),
          borderColor: accent,
          backgroundColor: accent + '22',
          fill: true,
          tension: .3,
          pointRadius: 6,
          pointHoverRadius: 8,
          pointBackgroundColor: scans.map(s => (s.has_tumor ? (css.getPropertyValue('--t-' + s.tumor_type).trim() || danger) : ok)),
          pointBorderColor: '#0a0e13',
          pointBorderWidth: 2,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { intersect: false, mode: 'index' },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: ctx => ` ${ctx.parsed.y.toFixed(3)}% of brain area`,
              afterLabel: ctx => scans[ctx.dataIndex].has_tumor ? ' ' + typeName(scans[ctx.dataIndex].tumor_type) : ' No tumor',
            },
          },
        },
        scales: {
          x: { grid: { color: line }, ticks: { color: muted } },
          y: { beginAtZero: true, grid: { color: line }, ticks: { color: muted, callback: v => v + '%' } },
        },
      },
    };
    if (chart) chart.destroy();
    chart = new Chart($('growthChart'), cfg);
  }

  function fillCompare() {
    if (scans.length < 2) return;
    const opts = scans.map(s => `<option value="${s.id}">${fmtDate(s.scan_date)} · ${s.has_tumor ? esc(typeName(s.tumor_type)) + ' ' + fmtPct(s.tumor_ratio) : 'Clear'}</option>`).join('');
    $('cmpA').innerHTML = opts;
    $('cmpB').innerHTML = opts;
    $('cmpA').value = scans[scans.length - 2].id;
    $('cmpB').value = scans[scans.length - 1].id;
    $('cmpResult').hidden = true;
  }

  $('cmpBtn').addEventListener('click', async () => {
    const a = $('cmpA').value, b = $('cmpB').value;
    if (a === b) { toast('Pick two different scans', 'error'); return; }
    try {
      const r = await api(`/api/compare?a=${a}&b=${b}`);
      const banner = $('cmpBanner');
      banner.className = 'cmp-banner ' + r.status;
      const val = r.change_pct == null ? 'New' : `${r.change_pct > 0 ? '+' : ''}${r.change_pct.toFixed(1)}%`;
      banner.innerHTML = `<strong>${val}</strong><span>${STATUS_TEXT[r.status]} over ${periodText(r.days_between)} · ${fmtPct(r.before.tumor_ratio)} → ${fmtPct(r.after.tumor_ratio)} of brain area</span>` +
        (r.type_changed ? `<span>· Classified type changed: ${esc(typeName(r.before.tumor_type))} → ${esc(typeName(r.after.tumor_type))} — review recommended</span>` : '');
      $('cmpImgA').src = r.before.result_url;
      $('cmpImgB').src = r.after.result_url;
      const cap = s => `${fmtDate(s.scan_date)} · ${s.has_tumor ? typeName(s.tumor_type) : 'Clear'}`;
      $('cmpCapA').textContent = cap(r.before);
      $('cmpCapB').textContent = cap(r.after);
      $('cmpResult').hidden = false;
    } catch (err) { toast(err.message, 'error'); }
  });

  $('deletePatient').addEventListener('click', async () => {
    if (!confirm('Delete this patient and all their scans? This cannot be undone.')) return;
    try { await api(`/api/patients/${pid}`, { method: 'DELETE' }); location.href = '/patients'; }
    catch (err) { toast(err.message, 'error'); }
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') $('imgModal').hidden = true; });

  load();
})();
