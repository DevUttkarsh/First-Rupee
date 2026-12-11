(function () {
  const sidebar = document.getElementById('appSidebar');
  const mobileBtn = document.getElementById('mobileMenuBtn');
  if (mobileBtn && sidebar) {
    mobileBtn.addEventListener('click', () => sidebar.classList.toggle('open'));
  }

  // User dropdown toggle
  const userBtn = document.getElementById('userMenuBtn');
  const userMenu = document.getElementById('userMenuDropdown');
  if (userBtn && userMenu) {
    userBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      userMenu.classList.toggle('open');
    });
    document.addEventListener('click', () => userMenu.classList.remove('open'));
  }

  // Alert right-side detail drawer
  const drawer = document.getElementById('alertDetailDrawer');
  const backdrop = document.getElementById('drawerBackdrop');
  const drawerBody = document.getElementById('drawerBodyContent');
  const drawerTitle = document.getElementById('drawerTitleText');
  const closeBtn = document.getElementById('closeDrawerBtn');

  function closeDrawer() {
    if (drawer) drawer.classList.remove('open');
    if (backdrop) backdrop.classList.remove('open');
  }
  if (closeBtn) closeBtn.addEventListener('click', closeDrawer);
  if (backdrop) backdrop.addEventListener('click', closeDrawer);

  document.querySelectorAll('[data-alert-drawer]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const alertId = btn.getAttribute('data-alert-drawer');
      if (!drawer || !drawerBody) return;
      drawerTitle.textContent = 'Alert #' + alertId + ' — Evidence & Score Breakdown';
      drawerBody.innerHTML = '<p class="text-muted">Loading verified evidence from SQLite...</p>';
      drawer.classList.add('open');
      if (backdrop) backdrop.classList.add('open');

      try {
        const resp = await fetch('/api/alerts/' + encodeURIComponent(alertId));
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const data = await resp.json();
        const a = data.alert;
        const reasons = (data.reasons || []).map((r) => `<li>${escapeHtml(r)}</li>`).join('');
        const refs = (data.matched_refs || []).map((r) => `<span class="badge badge-neutral mono">${escapeHtml(r)}</span>`).join(' ');
        drawerBody.innerHTML = `
          <div class="alert-banner alert-warning" style="margin-bottom:14px;">
            <span><strong>Responsible AI Notice:</strong> AI-generated risk indicators require human verification and do not constitute proof of fraud or corruption.</span>
          </div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
            <div>
              <div class="text-muted" style="font-size:12px;">${escapeHtml(a.anomaly_category)}</div>
              <strong class="mono" style="font-size:16px;">${escapeHtml(a.transaction_id || ('Alert #' + a.id))}</strong>
            </div>
            <span class="badge badge-${escapeHtml((a.risk_level || 'low').toLowerCase())}" style="font-size:14px;">
              ${escapeHtml(a.risk_level)} (${a.risk_score}/100)
            </span>
          </div>
          <div class="card" style="margin-bottom:14px;">
            <div class="card-header"><h4 class="card-title">Risk Score Component Breakdown</h4></div>
            <div class="card-body">
              ${scoreRow('Duplicate Risk (max 30)', a.duplicate_score, 30)}
              ${scoreRow('ML & Statistical (max 25)', a.ml_score, 25)}
              ${scoreRow('Budget Deviation (max 20)', a.budget_score, 20)}
              ${scoreRow('Vendor Risk (max 15)', a.vendor_score, 15)}
              ${scoreRow('Approval Control (max 10)', a.approval_score, 10)}
            </div>
          </div>
          <p><strong>Actual:</strong> ${escapeHtml(a.actual_value || 'N/A')}<br>
             <strong>Benchmark:</strong> ${escapeHtml(a.benchmark_value || 'N/A')}<br>
             <strong>Method:</strong> ${escapeHtml(a.detection_method)}</p>
          <p><strong>Triggering Findings:</strong></p>
          <ul style="padding-left:18px;margin-top:4px;">${reasons || '<li>No detail rows</li>'}</ul>
          ${refs ? `<p><strong>Matched References:</strong><br>${refs}</p>` : ''}
          <div class="card" style="background:#F8FAFC;">
            <div class="card-body">
              <div style="font-size:11px;font-weight:600;color:#64748B;margin-bottom:4px;">${escapeHtml(data.assistant_brief.engine_label)}</div>
              <pre style="white-space:pre-wrap;font-family:inherit;font-size:12.5px;margin:0;">${escapeHtml(data.assistant_brief.text)}</pre>
            </div>
          </div>
          <div style="margin-top:14px;display:flex;gap:8px;">
            <a href="/alerts/${a.id}" class="btn btn-primary">Open Full Investigation Page</a>
          </div>
        `;
      } catch (err) {
        drawerBody.innerHTML = `<div class="alert-banner alert-danger">Could not load alert details (${escapeHtml(err.message)}).</div>`;
      }
    });
  });

  function scoreRow(label, val, max) {
    const pct = Math.min(100, Math.round((Number(val || 0) / max) * 100));
    return `
      <div style="margin-bottom:8px;">
        <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:3px;">
          <span>${label}</span><strong class="mono">${val || 0} / ${max}</strong>
        </div>
        <div class="progress-track"><div class="progress-fill ${pct >= 70 ? 'danger' : ''}" style="width:${pct}%"></div></div>
      </div>`;
  }

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }
})();
