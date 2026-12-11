// Pure Vanilla JS Canvas Chart Renderer for FIRST-RUPEE

function drawGroupedFinancialChart(canvasId, rows) {
  const canvas = document.getElementById(canvasId);
  if (!canvas || !rows || rows.length === 0) return;
  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;
  ctx.clearRect(0, 0, W, H);

  const pad = { top: 38, right: 20, bottom: 48, left: 74 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const series = [
    { key: "total_allocated", label: "Allocated", color: "#0f2942" },
    { key: "total_sanctioned", label: "Sanctioned", color: "#2563eb" },
    { key: "total_released", label: "Released", color: "#d97706" },
    { key: "total_expenditure", label: "Expenditure", color: "#047857" },
  ];

  let maxVal = 0;
  rows.forEach((r) => {
    series.forEach((s) => {
      if ((r[s.key] || 0) > maxVal) maxVal = r[s.key];
    });
  });
  if (maxVal === 0) maxVal = 1;

  // Grid lines
  ctx.strokeStyle = "#e2e8f0";
  ctx.fillStyle = "#526377";
  ctx.font = "11px Segoe UI, sans-serif";
  for (let i = 0; i <= 4; i++) {
    const y = pad.top + plotH - (plotH * i) / 4;
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(W - pad.right, y);
    ctx.stroke();
    const valCr = ((maxVal * i) / 4 / 1e7).toFixed(1);
    ctx.textAlign = "right";
    ctx.fillText(`₹${valCr} Cr`, pad.left - 8, y + 4);
  }

  // Bars
  const groupW = plotW / rows.length;
  const barW = Math.min(26, (groupW * 0.72) / series.length);

  rows.forEach((r, idx) => {
    const startX = pad.left + idx * groupW + (groupW - barW * series.length) / 2;
    series.forEach((s, sIdx) => {
      const val = r[s.key] || 0;
      const barH = (val / maxVal) * plotH;
      const x = startX + sIdx * barW;
      const y = pad.top + plotH - barH;
      ctx.fillStyle = s.color;
      ctx.fillRect(x, y, barW - 2, barH);
    });
    ctx.fillStyle = "#162230";
    ctx.textAlign = "center";
    ctx.font = "12px Segoe UI, sans-serif";
    ctx.fillText(r.financial_year, pad.left + idx * groupW + groupW / 2, H - 18);
  });

  // Legend
  let lx = pad.left;
  series.forEach((s) => {
    ctx.fillStyle = s.color;
    ctx.fillRect(lx, 10, 12, 12);
    ctx.fillStyle = "#162230";
    ctx.textAlign = "left";
    ctx.font = "12px Segoe UI, sans-serif";
    ctx.fillText(s.label, lx + 16, 20);
    lx += 105;
  });
}

function drawUtilisationTrendChart(canvasId, historical, estimates) {
  const canvas = document.getElementById(canvasId);
  if (!canvas || !historical || historical.length === 0) return;
  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;
  ctx.clearRect(0, 0, W, H);

  const allPoints = [
    ...historical.map((h) => ({ fy: h.financial_year, val: h.utilisation_pct, est: false })),
    ...(estimates || []).map((e) => ({ fy: e.financial_year + " (Est)", val: e.estimated_utilisation_pct, est: true })),
  ];

  const pad = { top: 30, right: 30, bottom: 45, left: 55 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  ctx.strokeStyle = "#e2e8f0";
  ctx.fillStyle = "#526377";
  ctx.font = "11px Segoe UI, sans-serif";
  for (let p = 0; p <= 100; p += 25) {
    const y = pad.top + plotH - (plotH * p) / 100;
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(W - pad.right, y);
    ctx.stroke();
    ctx.textAlign = "right";
    ctx.fillText(`${p}%`, pad.left - 8, y + 4);
  }

  const coords = allPoints.map((pt, i) => {
    const x = pad.left + (allPoints.length === 1 ? plotW / 2 : (plotW * i) / (allPoints.length - 1));
    const clamped = Math.max(0, Math.min(100, pt.val));
    const y = pad.top + plotH - (plotH * clamped) / 100;
    return { ...pt, x, y };
  });

  // Historical line
  ctx.strokeStyle = "#0f2942";
  ctx.lineWidth = 2.5;
  ctx.beginPath();
  coords.forEach((c, i) => {
    if (!c.est) {
      if (i === 0) ctx.moveTo(c.x, c.y);
      else ctx.lineTo(c.x, c.y);
    }
  });
  ctx.stroke();

  // Estimated dashed line
  const lastHistIdx = historical.length - 1;
  if (estimates && estimates.length > 0 && lastHistIdx >= 0) {
    ctx.save();
    ctx.setLineDash([6, 4]);
    ctx.strokeStyle = "#d97706";
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    ctx.moveTo(coords[lastHistIdx].x, coords[lastHistIdx].y);
    for (let i = lastHistIdx + 1; i < coords.length; i++) {
      ctx.lineTo(coords[i].x, coords[i].y);
    }
    ctx.stroke();
    ctx.restore();
  }

  // Points & labels
  coords.forEach((c) => {
    ctx.fillStyle = c.est ? "#d97706" : "#0f2942";
    ctx.beginPath();
    ctx.arc(c.x, c.y, 5, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#162230";
    ctx.textAlign = "center";
    ctx.font = "11px Segoe UI, sans-serif";
    ctx.fillText(`${c.val}%`, c.x, c.y - 10);
    ctx.fillText(c.fy, c.x, H - 16);
  });
}
