// Automation Pricing page — standalone client-side calculator, no API calls.
// Ports the logic from the working "Automation Cost Estimator" draft
// (spreadsheet + Claude Artifact) into the portal as a real page so it's not
// living outside the app. Three pricing variations (rate card / blended
// package / effort build-up) plus a separate enablement & support breakup,
// all driven off one shared set of assumption inputs.

let _apLoaded = false;

const AP_VOLUMES = [100, 200, 300];

const AP_BREAKUP_ITEMS = [
  { name: 'Framework Environment Tuning', desc: "Point the existing framework at client URLs, roles, and credentials; adjust locators for tenant customizations.", d100: 5, d200: 6, d300: 7 },
  { name: 'Test Data Preparation &amp; Refresh', desc: 'Source or synthesize test data for the scoped scripts; one refresh cycle.', d100: 3, d200: 5, d300: 8 },
  { name: 'Sanity / Smoke Validation', desc: 'Run the tuned scripts once end to end to confirm the environment is clean before the batch starts.', d100: 2, d200: 2, d300: 3 },
  { name: 'Execution Enablement &amp; Handover', desc: 'Runbook, credentials handover, CI trigger if applicable, walkthrough session.', d100: 3, d200: 3, d300: 4 },
];

function apInit() {
  if (_apLoaded) return;
  _apLoaded = true;
  ['ap-rate', 'ap-eff-low', 'ap-eff-med', 'ap-eff-high', 'ap-exec-low', 'ap-exec-med', 'ap-exec-high',
   'ap-mix-low', 'ap-mix-med', 'ap-mix-high']
    .forEach(id => document.getElementById(id).addEventListener('input', apRender));
  apRender();
}

function apMoney(n) {
  return '$' + Math.round(n).toLocaleString('en-US');
}

function apDays(n) {
  return (Math.round(n * 100) / 100).toLocaleString('en-US') + ' d';
}

function apReadInputs() {
  // A negative price or volume has no meaning here: it is read as zero rather than flowing into the totals.
  const num = (id) => Math.max(0, +document.getElementById(id).value || 0);
  return {
    rate: num('ap-rate'),
    eff: { low: num('ap-eff-low'), med: num('ap-eff-med'), high: num('ap-eff-high') },
    exec: { low: num('ap-exec-low'), med: num('ap-exec-med'), high: num('ap-exec-high') },
    mix: { low: num('ap-mix-low'), med: num('ap-mix-med'), high: num('ap-mix-high') },
  };
}

function apRender() {
  const { rate, eff, exec: execEff, mix } = apReadInputs();

  // ---- Variation 1: rate card ----
  const tiers = [
    { key: 'low', label: 'Low', cls: 'risk-low', eff: eff.low },
    { key: 'med', label: 'Medium', cls: 'risk-medium', eff: eff.med },
    { key: 'high', label: 'High', cls: 'risk-high', eff: eff.high },
  ];
  document.getElementById('ap-v1-body').innerHTML = tiers.map(t => {
    const perScript = t.eff * rate;
    return `<tr>
      <td><span class="header-badge ${t.cls}">${t.label}</span></td>
      <td style="text-align:right;">${apDays(t.eff)}</td>
      <td style="text-align:right;">${apMoney(perScript)}</td>
      ${AP_VOLUMES.map(v => `<td style="text-align:right;font-weight:700;">${apMoney(perScript * v)}</td>`).join('')}
    </tr>`;
  }).join('');

  // ---- Variation 2 & 3: blended package ----
  const mixTotal = mix.low + mix.med + mix.high;
  const mixSum = mixTotal || 1;
  const v2rows = [];
  const v3blocks = [];

  AP_VOLUMES.forEach(v => {
    const nLow = Math.round(v * mix.low / mixSum);
    const nMed = Math.round(v * mix.med / mixSum);
    const nHigh = v - nLow - nMed;

    const dLow = nLow * eff.low, dMed = nMed * eff.med, dHigh = nHigh * eff.high;
    const totalDays = dLow + dMed + dHigh;
    const totalCost = totalDays * rate;

    v2rows.push(`<tr>
      <td style="font-weight:700;">${v} scripts</td>
      <td style="text-align:right;">${nLow}</td>
      <td style="text-align:right;">${nMed}</td>
      <td style="text-align:right;">${nHigh}</td>
      <td style="text-align:right;">${apDays(totalDays)}</td>
      <td style="text-align:right;font-weight:700;">${apMoney(totalCost)}</td>
      <td style="text-align:right;">${apMoney(totalCost / v)}</td>
    </tr>`);

    v3blocks.push(`
      <table class="data-table" style="margin-bottom:18px;">
        <thead>
          <tr><th colspan="6" style="font-weight:700;font-size:14px;text-transform:none;letter-spacing:0;color:var(--ib-text);padding-top:14px;">${v}-Script Package</th></tr>
          <tr>
            <th>Tier</th><th style="text-align:right;"># Scripts</th><th style="text-align:right;">Effort / script</th>
            <th style="text-align:right;">Total effort</th><th style="text-align:right;">$ / script</th><th style="text-align:right;">Line cost</th>
          </tr>
        </thead>
        <tbody>
          <tr><td><span class="header-badge risk-low">Low</span></td><td style="text-align:right;">${nLow}</td><td style="text-align:right;">${apDays(eff.low)}</td><td style="text-align:right;">${apDays(dLow)}</td><td style="text-align:right;">${apMoney(eff.low * rate)}</td><td style="text-align:right;">${apMoney(dLow * rate)}</td></tr>
          <tr><td><span class="header-badge risk-medium">Medium</span></td><td style="text-align:right;">${nMed}</td><td style="text-align:right;">${apDays(eff.med)}</td><td style="text-align:right;">${apDays(dMed)}</td><td style="text-align:right;">${apMoney(eff.med * rate)}</td><td style="text-align:right;">${apMoney(dMed * rate)}</td></tr>
          <tr><td><span class="header-badge risk-high">High</span></td><td style="text-align:right;">${nHigh}</td><td style="text-align:right;">${apDays(eff.high)}</td><td style="text-align:right;">${apDays(dHigh)}</td><td style="text-align:right;">${apMoney(eff.high * rate)}</td><td style="text-align:right;">${apMoney(dHigh * rate)}</td></tr>
          <tr style="font-weight:700;border-top:2px solid var(--ib-text);"><td colspan="3" style="padding:10px 12px;">Total</td><td style="text-align:right;padding:10px 12px;">${apDays(totalDays)}</td><td style="text-align:right;padding:10px 12px;">${apMoney(totalCost / v)}</td><td style="text-align:right;padding:10px 12px;">${apMoney(totalCost)}</td></tr>
        </tbody>
      </table>`);
  });

  // With every mix percentage at zero the split would put all scripts in the High tier and show a
  // plausible-looking price for it, so ask for a mix instead.
  document.getElementById('ap-v2-body').innerHTML = mixTotal ? v2rows.join('') : '<tr><td colspan="7">Enter a tier mix above zero to see package prices.</td></tr>';
  document.getElementById('ap-v3-container').innerHTML = mixTotal ? v3blocks.join('') : '<p style="color:var(--ib-text-2);">Enter a tier mix above zero to see package prices.</p>';

  // ---- Breakup table ----
  document.getElementById('ap-breakup-body').innerHTML = AP_BREAKUP_ITEMS.map(item => `
    <tr>
      <td style="font-weight:700;">${item.name}</td>
      <td style="white-space:normal;min-width:260px;color:var(--ib-text-2);font-size:12.5px;">${item.desc}</td>
      <td style="text-align:right;">${apMoney(item.d100 * rate)} <span style="color:var(--ib-text-2);font-weight:400;">(${apDays(item.d100)})</span></td>
      <td style="text-align:right;">${apMoney(item.d200 * rate)} <span style="color:var(--ib-text-2);font-weight:400;">(${apDays(item.d200)})</span></td>
      <td style="text-align:right;">${apMoney(item.d300 * rate)} <span style="color:var(--ib-text-2);font-weight:400;">(${apDays(item.d300)})</span></td>
    </tr>`).join('');

  ['100', '200', '300'].forEach(v => {
    const key = 'd' + v;
    const total = AP_BREAKUP_ITEMS.reduce((s, it) => s + it[key], 0) * rate;
    document.getElementById('ap-bu-total-' + v).textContent = apMoney(total);
  });

  // ---- Execution cost (one pass, per tier + blended) ----
  const execTiers = [
    { label: 'Low', cls: 'risk-low', eff: execEff.low },
    { label: 'Medium', cls: 'risk-medium', eff: execEff.med },
    { label: 'High', cls: 'risk-high', eff: execEff.high },
  ];
  document.getElementById('ap-exec-body').innerHTML = execTiers.map(t => {
    const perScript = t.eff * rate;
    return `<tr>
      <td><span class="header-badge ${t.cls}">${t.label}</span></td>
      <td style="text-align:right;">${apDays(t.eff)}</td>
      <td style="text-align:right;">${apMoney(perScript)}</td>
      ${AP_VOLUMES.map(v => `<td style="text-align:right;font-weight:700;">${apMoney(perScript * v)}</td>`).join('')}
    </tr>`;
  }).join('');

  const blendedExecPerScript = (mix.low * execEff.low + mix.med * execEff.med + mix.high * execEff.high) / mixSum * rate;
  document.getElementById('ap-exec-blended-row').innerHTML = `
    <td>Blended (mix above)</td>
    <td style="text-align:right;">n/a</td>
    <td style="text-align:right;">${apMoney(blendedExecPerScript)}</td>
    ${AP_VOLUMES.map(v => `<td style="text-align:right;">${apMoney(blendedExecPerScript * v)}</td>`).join('')}
  `;
}
