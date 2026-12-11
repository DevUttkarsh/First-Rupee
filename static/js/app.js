(function () {
  // Dark / Light Mode Toggle
  const themeBtn = document.getElementById('themeToggleBtn');
  const themeIcon = document.getElementById('themeToggleIcon');
  const themeLabel = document.getElementById('themeToggleLabel');

  function syncThemeUI(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    if (themeIcon) themeIcon.textContent = theme === 'light' ? '🌙' : '☀️';
    if (themeLabel) themeLabel.textContent = theme === 'light' ? 'Dark' : 'Light';
  }

  syncThemeUI(localStorage.getItem('fr_theme') || 'dark');

  if (themeBtn) {
    themeBtn.addEventListener('click', () => {
      const current = document.documentElement.getAttribute('data-theme') || 'dark';
      const next = current === 'dark' ? 'light' : 'dark';
      localStorage.setItem('fr_theme', next);
      syncThemeUI(next);
    });
  }

  // Workspace Sidebar Drawer (Phone & Tablet)
  const sidebar = document.getElementById('appSidebar');
  const sidebarBackdrop = document.getElementById('sidebarBackdrop');
  const mobileBtn = document.getElementById('mobileMenuBtn');
  const sidebarCloseBtn = document.getElementById('sidebarCloseBtn');

  function setSidebar(open) {
    if (!sidebar) return;
    sidebar.classList.toggle('open', open);
    if (sidebarBackdrop) sidebarBackdrop.classList.toggle('open', open);
  }
  if (mobileBtn) mobileBtn.addEventListener('click', () => setSidebar(!sidebar.classList.contains('open')));
  if (sidebarCloseBtn) sidebarCloseBtn.addEventListener('click', () => setSidebar(false));
  if (sidebarBackdrop) sidebarBackdrop.addEventListener('click', () => setSidebar(false));

  // Public Header Mobile Menu
  const publicMenuBtn = document.getElementById('publicMenuBtn');
  const publicNavLinks = document.getElementById('publicNavLinks');
  if (publicMenuBtn && publicNavLinks) {
    publicMenuBtn.addEventListener('click', () => publicNavLinks.classList.toggle('open'));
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
      drawerTitle.textContent = 'Alert #' + alertId + ' — Evidence';
      drawerBody.innerHTML = '<p class="text-muted">Loading evidence...</p>';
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
          <div class="alert-banner alert-warning" style="margin-bottom:12px;">
            <span><strong>Notice:</strong> AI indicators require human verification and are not proof of fraud.</span>
          </div>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:12px;">
            <div>
              <div class="text-muted" style="font-size:12px;">${escapeHtml(a.anomaly_category)}</div>
              <strong class="mono" style="font-size:15px;">${escapeHtml(a.transaction_id || ('Alert #' + a.id))}</strong>
            </div>
            <span class="badge badge-${escapeHtml((a.risk_level || 'low').toLowerCase())}" style="font-size:13px;">
              ${escapeHtml(a.risk_level)} (${a.risk_score}/100)
            </span>
          </div>
          <div class="card" style="margin-bottom:12px;">
            <div class="card-header"><h4 class="card-title">Score Breakdown</h4></div>
            <div class="card-body">
              ${scoreRow('Duplicate Risk (max 30)', a.duplicate_score, 30)}
              ${scoreRow('ML & Statistical (max 25)', a.ml_score, 25)}
              ${scoreRow('Budget Deviation (max 20)', a.budget_score, 20)}
              ${scoreRow('Vendor Risk (max 15)', a.vendor_score, 15)}
              ${scoreRow('Approval Control (max 10)', a.approval_score, 10)}
            </div>
          </div>
          <p style="font-size:13px;"><strong>Actual:</strong> ${escapeHtml(a.actual_value || 'N/A')}<br>
             <strong>Benchmark:</strong> ${escapeHtml(a.benchmark_value || 'N/A')}</p>
          <p style="font-size:13px;"><strong>Findings:</strong></p>
          <ul style="padding-left:18px;margin-top:4px;font-size:13px;">${reasons || '<li>No detail rows</li>'}</ul>
          ${refs ? `<p style="font-size:13px;"><strong>Matched Refs:</strong><br>${refs}</p>` : ''}
          <div style="margin-top:14px;">
            <a href="/alerts/${a.id}" class="btn btn-primary">Open Full Investigation</a>
          </div>
        `;
      } catch (err) {
        drawerBody.innerHTML = `<div class="alert-banner alert-danger">Could not load alert (${escapeHtml(err.message)}).</div>`;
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

  // Smooth Number Count-Up Animation for KPIs (supports integers & ₹ Indian currency format)
  function formatIndianNumber(num, decimals) {
    const neg = num < 0;
    const abs = Math.abs(num);
    const fixed = abs.toFixed(decimals);
    const parts = fixed.split('.');
    let whole = parts[0];
    if (whole.length > 3) {
      const last3 = whole.slice(-3);
      let rest = whole.slice(0, -3);
      const groups = [];
      while (rest.length > 2) {
        groups.unshift(rest.slice(-2));
        rest = rest.slice(0, -2);
      }
      if (rest) groups.unshift(rest);
      whole = groups.join(',') + ',' + last3;
    }
    const dec = decimals > 0 ? '.' + parts[1] : '';
    return (neg ? '-' : '') + whole + dec;
  }

  document.querySelectorAll('[data-countup]').forEach((el) => {
    const raw = (el.textContent || '').trim();
    const isInr = raw.includes('₹');
    const numericStr = raw.replace(/[^0-9.\-]/g, '');
    const target = parseFloat(numericStr);
    if (!Number.isFinite(target) || target === 0) return;

    const decimals = numericStr.includes('.') ? (numericStr.split('.')[1] || '').length : 0;
    const duration = 650;
    const start = performance.now();

    function tick(now) {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      const current = target * eased;
      const formatted = formatIndianNumber(current, decimals);
      el.textContent = isInr ? '₹' + formatted : formatted;
      if (t < 1) {
        requestAnimationFrame(tick);
      } else {
        el.textContent = raw;
      }
    }
    requestAnimationFrame(tick);
  });
})();
