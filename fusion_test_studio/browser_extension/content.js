(() => {
  if (globalThis.__infoBeansRecorderInstalled) return;
  globalThis.__infoBeansRecorderInstalled = true;
  let active = false, paused = false, eventCount = 0;
  const OVERLAY_ID = '__infobeans-recorder-overlay';
  const overlay = () => document.getElementById(OVERLAY_ID);
  const renderOverlay = (mode = 'recording', result = null, error = '') => {
    let root = overlay();
    if (!root) {
      root = document.createElement('div'); root.id = OVERLAY_ID;
      root.setAttribute('data-ib-recorder-ui', 'true'); document.documentElement.appendChild(root);
    }
    const saved = result?.test_case;
    root.innerHTML = `<div class="ib-rec-head"><span class="ib-rec-dot"></span><b>${saved ? 'Recording saved' : paused ? 'Recording paused' : 'Recording'}</b><button data-rec-action="minimize" aria-label="Minimize recorder">−</button></div>
      <div class="ib-rec-body"><strong>${saved ? saved.title : `${eventCount} action${eventCount === 1 ? '' : 's'} captured`}</strong>
      <small>${saved ? `Test Manager › Automated Tests › ${saved.id}` : 'You can navigate normally. Test data is captured safely.'}</small>
      ${error ? `<em>${error}</em>` : ''}<div class="ib-rec-actions">
      ${saved ? `<button data-rec-action="open">Open saved test</button>` : `<button data-rec-action="pause">${paused ? 'Resume' : 'Pause'}</button><button class="finish" data-rec-action="finish">Finish</button>`}</div></div>`;
    root.style.cssText = 'all:initial;position:fixed;right:22px;bottom:22px;z-index:2147483647;width:310px;background:#fff;color:#30303a;border:1px solid #d8d8df;border-radius:12px;box-shadow:0 16px 50px #0004;font:13px system-ui,sans-serif;overflow:hidden';
    const style = document.createElement('style'); style.textContent = `#${OVERLAY_ID} *{box-sizing:border-box}#${OVERLAY_ID} .ib-rec-head{display:flex;align-items:center;gap:8px;padding:11px 13px;background:#373742;color:#fff}#${OVERLAY_ID} .ib-rec-dot{width:9px;height:9px;border-radius:50%;background:#ea1b3d;box-shadow:0 0 0 4px #ea1b3d33}#${OVERLAY_ID} .ib-rec-head b{flex:1}#${OVERLAY_ID} button{border:0;border-radius:6px;padding:8px 11px;cursor:pointer;font:600 12px system-ui}#${OVERLAY_ID} .ib-rec-head button{background:transparent;color:#fff;font-size:18px;padding:0 4px}#${OVERLAY_ID} .ib-rec-body{display:grid;gap:8px;padding:14px}#${OVERLAY_ID} .ib-rec-body small{color:#676775;line-height:1.4}#${OVERLAY_ID} .ib-rec-body em{color:#a71930;font-style:normal}#${OVERLAY_ID} .ib-rec-actions{display:flex;justify-content:flex-end;gap:8px;margin-top:4px}#${OVERLAY_ID} .ib-rec-actions button{background:#eeeef2;color:#30303a}#${OVERLAY_ID} .ib-rec-actions .finish,#${OVERLAY_ID} [data-rec-action=open]{background:#ea1b3d;color:#fff}`; root.appendChild(style);
    root.querySelector('[data-rec-action="minimize"]')?.addEventListener('click', () => root.querySelector('.ib-rec-body').hidden = !root.querySelector('.ib-rec-body').hidden);
    root.querySelector('[data-rec-action="pause"]')?.addEventListener('click', () => { paused = !paused; renderOverlay(); });
    root.querySelector('[data-rec-action="finish"]')?.addEventListener('click', async () => {
      root.querySelector('.ib-rec-body strong').textContent = 'Finishing and saving…';
      const response = await chrome.runtime.sendMessage({type:'FINISH'});
      if (response?.ok) { active = false; renderOverlay('saved', response.result); }
      else renderOverlay('recording', null, response?.error || 'Unable to finish recording');
    });
    root.querySelector('[data-rec-action="open"]')?.addEventListener('click', () => chrome.runtime.sendMessage({type:'OPEN_TEST', caseId:saved.id}));
  };
  const safeAttributes = element => {
    const result = {};
    for (const key of ['id','name','role','type','data-testid','data-test-id','data-automation-id','data-oj-subid','aria-label','aria-labelledby','placeholder','title','alt','href']) {
      const value = element.getAttribute?.(key);
      if (value && value.length <= 500) result[key] = value;
    }
    return result;
  };
  const role = element => element.getAttribute?.('role') || ({A:'link',BUTTON:'button',SELECT:'combobox',TEXTAREA:'textbox'}[element.tagName] || (element.tagName === 'INPUT' ? ({checkbox:'checkbox',radio:'radio',range:'slider',button:'button',submit:'button'}[element.type] || 'textbox') : element.tagName.toLowerCase()));
  const label = element => element.labels?.[0]?.innerText?.trim() || element.getAttribute?.('aria-label') || element.placeholder || '';
  // Ordered frame-index path ("0/2" = frame 2 nested inside frame 0 of the top
  // page), computed once per injected context. Empty string means main frame.
  // Only used for depth <=2 at playback time -- deeper nesting is captured but
  // documented as a known, reviewable limitation, never guessed at.
  const framePath = (() => {
    if (window === window.top) return '';
    const indices = [];
    let w = window;
    try {
      while (w !== window.top) {
        const parent = w.parent;
        const idx = Array.prototype.indexOf.call(parent.frames, w);
        indices.unshift(idx);
        w = parent;
      }
    } catch (_error) { return ''; }
    return indices.join('/');
  })();
  // Bounded (max 3, max 8 ancestor hops) nearby heading/landmark text -- used
  // only as a deterministic tie-break scoring bonus server-side, never as a
  // standalone selector strategy.
  const ancestorContext = element => {
    const out = [];
    let node = element.parentElement, hops = 0;
    while (node && out.length < 3 && hops < 8) {
      hops++;
      const heading = node.querySelector?.(':scope > h1, :scope > h2, :scope > h3');
      const isLandmark = node.getAttribute?.('role') === 'region' || node.getAttribute?.('role') === 'navigation' || node.tagName === 'NAV';
      const labelledBy = isLandmark && node.getAttribute('aria-labelledby');
      const landmarkText = isLandmark ? (node.getAttribute('aria-label') || (labelledBy && document.getElementById(labelledBy)?.innerText) || '') : '';
      const text = (heading?.innerText || landmarkText || '').trim().slice(0, 120);
      if (text) out.push(text);
      node = node.parentElement;
    }
    return out;
  };
  // Diagnostic-only snapshot -- never used to choose or score a locator at
  // playback time (a different viewport makes recorded pixel positions
  // incomparable); surfaced to reviewers/healing proposals as audit context.
  const boundingBox = element => {
    const r = element.getBoundingClientRect?.();
    if (!r) return null;
    return { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height),
             viewport_width: window.innerWidth, viewport_height: window.innerHeight };
  };
  const send = (kind, element, value = null) => {
    if (!active || paused || element.closest?.(`[data-ib-recorder-ui]`)) return;
    const fieldName = label(element) || element.innerText?.trim() || element.type || '';
    const sensitive = /password|passwd|secret|token|authorization|cookie|api.?key|session/i.test(fieldName) || element.type === 'password';
    chrome.runtime.sendMessage({type:'CAPTURE_EVENT',event:{kind,title:document.title,url:location.href,ui_profile:'AUTO',role:role(element),name:(element.innerText?.trim() || element.getAttribute?.('aria-label') || '').slice(0,200),label:label(element).slice(0,200),attributes:safeAttributes(element),field_type:element.type || '',classification:sensitive?'SENSITIVE_REDACTED':(value === null?'NONE':'CONSTANT'),value:sensitive?null:value,frame_path:framePath,ancestor_context:ancestorContext(element),bounding_box:boundingBox(element)}}, response => { if (response?.ok) { eventCount = response.eventCount || eventCount + 1; renderOverlay(); } });
  };
  chrome.runtime.onMessage.addListener(message => {
    if (message.type === 'RECORDER_START') { active = true; paused = false; renderOverlay(); chrome.runtime.sendMessage({type:'CAPTURE_NAVIGATION',event:{kind:'NAVIGATE',title:document.title,url:location.href,ui_profile:'AUTO',role:'page',name:location.hostname,label:location.href,attributes:{},classification:'NONE',value:null,frame_path:framePath}}, response => { if (response?.ok) { eventCount = response.eventCount || eventCount + 1; renderOverlay(); } }); }
    if (message.type === 'RECORDER_STOP') { active = false; overlay()?.remove(); }
  });
  // event.composedPath()[0] (rather than event.target) gives the true
  // innermost originating element even when it lives inside an open shadow
  // root, where a document-level listener would otherwise see event.target
  // retargeted to the shadow host. Closed shadow roots remain a genuine,
  // documented platform limitation for anything beyond the click target itself
  // (enumerating siblings/ancestors inside a closed root is not possible from
  // a content script).
  const innermostTarget = event => { const path = event.composedPath?.(); const first = path && path[0]; return (first instanceof Element) ? first : event.target; };
  document.addEventListener('click', event => { const target=innermostTarget(event); const element=target.closest?.('button,a,[role="button"],[role="option"],[role="row"]'); if(element)send('CLICK',element); }, true);
  document.addEventListener('change', event => { const element=innermostTarget(event);if(!element.matches?.('input,textarea,select,[role="combobox"]'))return;const kind=element.matches('select,[role="combobox"]')?'SELECT_VALUE':'ENTER_TEXT';const value=element.matches('input[type="checkbox"],input[type="radio"]')?String(element.checked):element.value;send(kind,element,value); }, true);
})();
