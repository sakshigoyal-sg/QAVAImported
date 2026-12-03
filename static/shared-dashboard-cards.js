'use strict';

window.QavaDashboardCards = (() => {
  // Ring donut with a light track behind the data arcs and a two-line
  // headline (value + caption) in the center — the chart shape every
  // enterprise QA dashboard (Opkey, Tricentis, Datadog) leads with.
  function donutSvg(segments, opts) {
    opts = opts || {};
    const size = opts.size || 148;
    const stroke = opts.stroke || 18;
    const r = (size - stroke) / 2;
    const cx = size / 2, cy = size / 2;
    const circumference = 2 * Math.PI * r;
    const total = segments.reduce((sum, s) => sum + (s.value || 0), 0);
    const track = `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--hd-track)" stroke-width="${stroke}"/>`;
    let arcs = '';
    if (total) {
      const visible = segments.filter(s => s.value > 0);
      let offset = 0;
      arcs = visible.map(s => {
        const len = (s.value / total) * circumference;
        const el = `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${s.color}" stroke-width="${stroke}" stroke-dasharray="${len.toFixed(2)} ${(circumference - len).toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 ${cx} ${cy})"><title>${escapeHtml(s.label)}: ${s.value}</title></circle>`;
        offset += len;
        return el;
      }).join('');
    }
    const center = opts.center
      ? `<text x="${cx}" y="${cy - 4}" text-anchor="middle" class="pd-donut-center-value">${escapeHtml(String(opts.center.value))}</text>
         <text x="${cx}" y="${cy + 14}" text-anchor="middle" class="pd-donut-center-caption">${escapeHtml(opts.center.caption || '')}</text>`
      : '';
    // Text alternative (WCAG 1.1.1): role="img" needs a name. Summarise the same
    // numbers the visible legend shows, so a screen-reader user gets the chart's data.
    const parts = segments.filter(s => s && s.label).map(s => `${s.label} ${s.value || 0}`);
    const head = opts.center ? `${opts.center.value} ${opts.center.caption || ''}`.trim() : '';
    const alt = [opts.title, head, parts.join(', ')].filter(Boolean).join('. ') || 'Chart: no data recorded yet';
    return `<svg class="pd-donut-svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" role="img" aria-label="${escapeHtml(alt)}">${track}${arcs}${center}</svg>`;
  }

  function resultBar(result) {
    const statuses = [['passed', 'pass'], ['failed', 'fail'], ['blocked', 'blocked']];
    const total = statuses.reduce((sum, [key]) => sum + ((result && result[key]) || 0), 0);
    if (!total) return '<div class="pd-stack pd-stack-empty"></div>';
    const segments = statuses.filter(([key]) => result[key] > 0).map(([key, cls]) =>
      `<span class="pd-stack-seg ${cls}" style="width:${100 * result[key] / total}%" title="${key}: ${Number(result[key])}"></span>`);
    return `<div class="pd-stack">${segments.join('')}</div>`;
  }

  function kpiCard(o) {
    const bar = o.result ? resultBar(o.result) : (o.pct != null
      ? `<div class="pd-kpi-bar"><div class="pd-kpi-bar-fill" style="width:${Math.max(0, Math.min(100, o.pct))}%"></div></div>`
      : '');
    // o.onClick is always a hardcoded JS call this file constructs, never
    // user-supplied data — inserted raw (escapeHtml would mangle the quotes
    // an onclick="..." attribute needs).
    const clickable = o.onClick ? ` pd-clickable" onclick="${o.onClick}" role="button" tabindex="0"` : '"';
    return `
      <div class="pd-kpi pd-kpi-${o.tone}${clickable}>
        <div class="pd-kpi-top">
          <div class="pd-kpi-label">${escapeHtml(o.label)}</div>
          <div class="pd-kpi-icon">${o.icon}</div>
        </div>
        <div class="pd-kpi-value">${escapeHtml(String(o.value))}</div>
        <div class="pd-kpi-sub" title="${escapeHtml(o.sub || '')}">${escapeHtml(o.sub || '')}</div>
        ${bar}
      </div>`;
  }

  function donutCard(o) {
    const total = o.segments.reduce((sum, s) => sum + (s.value || 0), 0);
    const legend = o.segments.map(s => {
      const pct = total ? Math.round((s.value / total) * 100) : 0;
      return `
        <div class="pd-legend-row">
          <span class="pd-legend-dot" style="background:${s.color}"></span>
          <span class="pd-legend-label">${escapeHtml(s.label)}</span>
          <span class="pd-legend-value">${s.value}</span>
          <span class="pd-legend-pct">${pct}%</span>
        </div>`;
    }).join('');
    const body = total
      ? `<div class="pd-dc-body">
           ${donutSvg(o.segments, { center: o.center, title: o.title })}
           <div class="pd-legend">${legend}</div>
         </div>`
      : `<div class="pd-dc-empty">${escapeHtml(o.empty || 'No data recorded yet.')}</div>`;
    // o.onClick is always a hardcoded JS call this file constructs, never
    // user-supplied data — inserted raw into the attribute.
    const clickable = o.onClick ? ` pd-clickable" onclick="${o.onClick}" role="button" tabindex="0"` : '"';
    return `
      <div class="pd-dc${clickable}>
        <div class="pd-dc-head">
          <div class="pd-dc-title">${escapeHtml(o.title)}</div>
          ${o.subtitle ? `<div class="pd-dc-subtitle">${escapeHtml(o.subtitle)}</div>` : ''}
        </div>
        ${body}
      </div>`;
  }

  // A suite row's click destination — Automation Operations' own inspector
  // drawer for that exact suite, not just the generic suite list. Reuses
  // automationInit()/_automationSuitesById as-is (no parallel suite-lookup
  // built here): automationInit() awaits the real data fetch before this
  // function's continuation runs, so the id lookup below only ever races a
  // project that genuinely has no such suite, never a slow load.
  return Object.freeze({ donutSvg, kpiCard, donutCard, resultBar });
})();
