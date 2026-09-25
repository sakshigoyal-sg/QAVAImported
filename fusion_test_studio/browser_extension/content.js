(() => {
  if (globalThis.__infoBeansRecorderInstalled) return;
  globalThis.__infoBeansRecorderInstalled = true;
  let active = false, paused = false, eventCount = 0;
  // Same phrasing table as normalizer.py's ACTION_DESCRIPTIONS -- kept in
  // sync deliberately so the live preview reads the same way the eventual
  // Studio review table will describe the same step. Bounded to the last 3
  // so the overlay never grows unbounded during a long recording.
  const ACTION_DESCRIPTIONS = { CLICK: 'Select {target}', ENTER_TEXT: 'Enter a value in {target}', SELECT_VALUE: 'Select a value for {target}', NAVIGATE: 'Navigate to {target}' };
  const recentActions = [];
  const describeAction = (kind, target) => (ACTION_DESCRIPTIONS[kind] || '{target}').replace('{target}', target || 'this element');
  // Action descriptions are built from page-authored text (element labels,
  // aria-label, visible text) and rendered into the overlay's innerHTML --
  // escape before interpolating, since this is otherwise a live XSS surface
  // the count-only overlay never had.
  const escapeHtml = value => String(value).replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
  const OVERLAY_ID = '__infobeans-recorder-overlay';
  const overlay = () => document.getElementById(OVERLAY_ID);
  // Persisted per-origin so the overlay doesn't reopen on top of whatever it
  // was last dragged away from on this site. Loaded once, best-effort --
  // if it hasn't resolved by the time the overlay is first created, the
  // overlay just opens at the default corner for this render.
  const POSITION_KEY = `ib-recorder-pos:${location.origin}`;
  let dragPosition = null;
  const positionReady = chrome.storage.local.get(POSITION_KEY).then(saved => { dragPosition = saved[POSITION_KEY] || null; }).catch(() => {});
  const renderOverlay = (mode = 'recording', result = null, error = '') => {
    let root = overlay();
    const isNew = !root;
    if (isNew) {
      root = document.createElement('div'); root.id = OVERLAY_ID;
      root.setAttribute('data-ib-recorder-ui', 'true'); document.documentElement.appendChild(root);
      const positionStyle = dragPosition ? `left:${dragPosition.left}px;top:${dragPosition.top}px` : 'right:22px;bottom:22px';
      // Set once at creation only -- re-running this on every re-render
      // (the overlay re-renders after every captured event) would silently
      // snap a manually dragged overlay back to the default corner.
      root.style.cssText = `all:initial;position:fixed;${positionStyle};z-index:2147483647;width:310px;background:#fff;color:#30303a;border:1px solid #d8d8df;border-radius:12px;box-shadow:0 16px 50px #0004;font:13px system-ui,sans-serif;overflow:hidden`;
    }
    const saved = result?.test_case;
    root.innerHTML = `<div class="ib-rec-head"><span class="ib-rec-dot"></span><b>${saved ? 'Recording saved' : paused ? 'Recording paused' : 'Recording'}</b><button data-rec-action="minimize" aria-label="Minimize recorder">−</button></div>
      <div class="ib-rec-body"><strong>${saved ? saved.title : `${eventCount} action${eventCount === 1 ? '' : 's'} captured`}</strong>
      <small>${saved ? `Test Manager › Automated Tests › ${saved.id}` : 'You can navigate normally. Test data is captured safely.'}</small>
      ${(!saved && recentActions.length) ? `<ul class="ib-rec-recent">${recentActions.slice(-3).reverse().map(text => `<li>${escapeHtml(text)}</li>`).join('')}</ul>` : ''}
      ${error ? `<em>${error}</em>` : ''}<div class="ib-rec-actions">
      ${saved ? `<button data-rec-action="open">Open saved test</button>` : `${eventCount > 0 ? `<button data-rec-action="undo">Undo last</button>` : ''}<button data-rec-action="pause">${paused ? 'Resume' : 'Pause'}</button><button class="finish" data-rec-action="finish">Finish</button>`}</div></div>`;
    const style = document.createElement('style'); style.textContent = `#${OVERLAY_ID} *{box-sizing:border-box}#${OVERLAY_ID} .ib-rec-head{display:flex;align-items:center;gap:8px;padding:11px 13px;background:#373742;color:#fff;cursor:move;user-select:none}#${OVERLAY_ID} .ib-rec-dot{width:9px;height:9px;border-radius:50%;background:#ea1b3d;box-shadow:0 0 0 4px #ea1b3d33}#${OVERLAY_ID} .ib-rec-head b{flex:1}#${OVERLAY_ID} button{border:0;border-radius:6px;padding:8px 11px;cursor:pointer;font:600 12px system-ui}#${OVERLAY_ID} .ib-rec-head button{background:transparent;color:#fff;font-size:18px;padding:0 4px;cursor:pointer}#${OVERLAY_ID} .ib-rec-body{display:grid;gap:8px;padding:14px}#${OVERLAY_ID} .ib-rec-body small{color:#676775;line-height:1.4}#${OVERLAY_ID} .ib-rec-body em{color:#a71930;font-style:normal}#${OVERLAY_ID} .ib-rec-recent{margin:0;padding:0;list-style:none;display:grid;gap:3px}#${OVERLAY_ID} .ib-rec-recent li{color:#565665;font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}#${OVERLAY_ID} .ib-rec-actions{display:flex;justify-content:flex-end;gap:8px;margin-top:4px}#${OVERLAY_ID} .ib-rec-actions button{background:#eeeef2;color:#30303a}#${OVERLAY_ID} .ib-rec-actions .finish,#${OVERLAY_ID} [data-rec-action=open]{background:#ea1b3d;color:#fff}`; root.appendChild(style);
    root.querySelector('[data-rec-action="minimize"]')?.addEventListener('click', () => root.querySelector('.ib-rec-body').hidden = !root.querySelector('.ib-rec-body').hidden);
    root.querySelector('[data-rec-action="pause"]')?.addEventListener('click', () => { paused = !paused; renderOverlay(); });
    root.querySelector('[data-rec-action="undo"]')?.addEventListener('click', async () => {
      const response = await chrome.runtime.sendMessage({type:'DELETE_LAST_EVENT'});
      if (response?.ok) { eventCount = response.eventCount; recentActions.pop(); renderOverlay('recording', null, ''); }
      else renderOverlay('recording', null, response?.error || 'Unable to undo the last action');
    });
    root.querySelector('[data-rec-action="finish"]')?.addEventListener('click', async () => {
      root.querySelector('.ib-rec-body strong').textContent = 'Finishing and saving…';
      const response = await chrome.runtime.sendMessage({type:'FINISH'});
      if (response?.ok) { active = false; renderOverlay('saved', response.result); }
      else renderOverlay('recording', null, response?.error || 'Unable to finish recording');
    });
    root.querySelector('[data-rec-action="open"]')?.addEventListener('click', () => chrome.runtime.sendMessage({type:'OPEN_TEST', caseId:saved.id}));
    // Rebind every render, not just on creation: root.innerHTML above just
    // destroyed and recreated .ib-rec-head (same as every other button
    // handler in this function), so a listener attached only when isNew
    // would silently stop working after the very next re-render.
    attachDrag(root);
  };
  // Plain-pointer drag on the header (excluding the minimize button): tracks
  // the pointer delta and repositions via left/top, then persists the final
  // position per-origin so a reload/re-record on this site reopens where the
  // user left it instead of snapping back to the default corner.
  const attachDrag = root => {
    const head = root.querySelector('.ib-rec-head');
    if (!head) return;
    head.addEventListener('mousedown', event => {
      if (event.target.closest('[data-rec-action="minimize"]')) return;
      event.preventDefault();
      const startX = event.clientX, startY = event.clientY;
      const rect = root.getBoundingClientRect();
      const onMove = moveEvent => {
        const left = Math.max(0, Math.min(window.innerWidth - rect.width, rect.left + moveEvent.clientX - startX));
        const top = Math.max(0, Math.min(window.innerHeight - rect.height, rect.top + moveEvent.clientY - startY));
        root.style.left = `${left}px`; root.style.top = `${top}px`;
        root.style.right = 'auto'; root.style.bottom = 'auto';
        dragPosition = { left, top };
      };
      const onUp = () => {
        document.removeEventListener('mousemove', onMove); document.removeEventListener('mouseup', onUp);
        if (dragPosition) chrome.storage.local.set({ [POSITION_KEY]: dragPosition }).catch(() => {});
      };
      document.addEventListener('mousemove', onMove); document.addEventListener('mouseup', onUp);
    });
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
  // Addresses the common ADF/Redwood pattern where a cell's own control (a
  // link, an inline icon button) has no stable identity of its own, but the
  // repeating row it lives in does. Fails closed -- returns null (no
  // row_context captured at all) unless the row ancestor carries one of the
  // known stable attributes; a text-derived row key is deliberately never
  // used (row text like a customer name legitimately differs between
  // recording and playback environments). cell_index counts ONLY direct
  // element children of the row -- the exact same rule playback uses
  // (":scope > *"), so the index means the same thing on both ends.
  const ROW_CONTEXT_ATTRIBUTE_KEYS = ['data-oj-subid', 'data-testid', 'data-test-id', 'data-automation-id', 'id'];
  const rowContext = element => {
    const row = element.closest?.('tr, [role="row"], [data-oj-subid]');
    if (!row) return null;
    let attribute = null, value = null;
    for (const key of ROW_CONTEXT_ATTRIBUTE_KEYS) {
      const candidate = row.getAttribute(key);
      if (candidate) { attribute = key; value = candidate; break; }
    }
    if (!attribute) return null;
    let cell = element;
    while (cell && cell.parentElement !== row) cell = cell.parentElement;
    if (!cell) return null;
    const cellIndex = Array.prototype.indexOf.call(row.children, cell);
    if (cellIndex < 0) return null;
    return { attribute, value: value.slice(0, 300), cell_index: cellIndex };
  };
  // HTML5 drag-and-drop is strictly one-at-a-time per spec, so a single
  // module-scoped slot (not a stack) is enough. dragend always fires after
  // drop (or instead of it, on a cancelled/dropped-outside-a-target drag) --
  // clearing pendingDrag there unconditionally means a cancelled drag never
  // calls sendDrag: nothing is transmitted, fail-closed, not a half-formed
  // event. This only captures NATIVE HTML5 drag-and-drop (a "draggable"
  // element plus dragstart/drop events) -- Oracle Redwood's oj-list-view and
  // table row-reorder generally use native DnD and are captured, but a
  // custom pointer/mousedown-based drag simulation is NOT native
  // drag-and-drop and will not fire these events. That gap is a known,
  // documented limitation, not attempted via pointer-event simulation
  // (fragile, and playback replays via Playwright's native drag_to() anyway,
  // so a non-native recording couldn't play back faithfully either).
  let pendingDrag = null;
  const sendDrag = (sourceElement, targetElement) => {
    if (!active || paused) return;
    const sourceLabel = label(sourceElement) || sourceElement.innerText?.trim() || '';
    const targetLabel = label(targetElement) || targetElement.innerText?.trim() || '';
    chrome.runtime.sendMessage({type:'CAPTURE_EVENT',event:{kind:'DRAG_AND_DROP',title:document.title,url:location.href,ui_profile:'AUTO',
      role:role(sourceElement),name:(sourceElement.innerText?.trim() || sourceElement.getAttribute?.('aria-label') || '').slice(0,200),
      label:sourceLabel.slice(0,200),attributes:safeAttributes(sourceElement),
      target_role:role(targetElement),target_name:(targetElement.innerText?.trim() || targetElement.getAttribute?.('aria-label') || '').slice(0,200),
      target_label:targetLabel.slice(0,200),target_attributes:safeAttributes(targetElement),
      field_type:'',classification:'NONE',value:null,frame_path:framePath,
      ancestor_context:ancestorContext(sourceElement),bounding_box:boundingBox(sourceElement),row_context:rowContext(sourceElement)}}, response => {
      if (response?.ok) {
        eventCount = response.eventCount || eventCount + 1;
        recentActions.push(`Drag ${(sourceLabel || 'item').slice(0, 40)} to ${(targetLabel || 'target').slice(0, 40)}`);
        renderOverlay();
      }
    });
  };
  document.addEventListener('dragstart', event => {
    const target = innermostTarget(event);
    const element = target.closest?.('[draggable="true"], [draggable=""]');
    if (!element || element.closest?.('[data-ib-recorder-ui]')) { pendingDrag = null; return; }
    pendingDrag = element;
  }, true);
  document.addEventListener('drop', event => {
    if (!pendingDrag) return;
    const source = pendingDrag;
    pendingDrag = null;
    const target = innermostTarget(event);
    const dropTarget = target.closest?.('[data-oj-subid], tr, [role="row"], [role="listitem"], [role="option"]') || target;
    if (!dropTarget || dropTarget.closest?.('[data-ib-recorder-ui]')) return;
    sendDrag(source, dropTarget);
  }, true);
  document.addEventListener('dragend', () => { pendingDrag = null; }, true);
  const send = (kind, element, value = null) => {
    if (!active || paused || element.closest?.(`[data-ib-recorder-ui]`)) return;
    const fieldName = label(element) || element.innerText?.trim() || element.type || '';
    const sensitive = /password|passwd|secret|token|authorization|cookie|api.?key|session/i.test(fieldName) || element.type === 'password';
    chrome.runtime.sendMessage({type:'CAPTURE_EVENT',event:{kind,title:document.title,url:location.href,ui_profile:'AUTO',role:role(element),name:(element.innerText?.trim() || element.getAttribute?.('aria-label') || '').slice(0,200),label:label(element).slice(0,200),attributes:safeAttributes(element),field_type:element.type || '',classification:sensitive?'SENSITIVE_REDACTED':(value === null?'NONE':'CONSTANT'),value:sensitive?null:value,frame_path:framePath,ancestor_context:ancestorContext(element),bounding_box:boundingBox(element),row_context:rowContext(element)}}, response => {
      if (response?.ok) {
        eventCount = response.eventCount || eventCount + 1;
        // Only the target's name/label is ever shown here -- never the
        // entered value, sensitive or not, keeping this consistent with the
        // classification redaction already applied above.
        recentActions.push(describeAction(kind, (fieldName || '').slice(0, 60)));
        renderOverlay();
      }
    });
  };
  chrome.runtime.onMessage.addListener(message => {
    if (message.type === 'RECORDER_START') { active = true; paused = false; positionReady.then(() => { renderOverlay(); chrome.runtime.sendMessage({type:'CAPTURE_NAVIGATION',event:{kind:'NAVIGATE',title:document.title,url:location.href,ui_profile:'AUTO',role:'page',name:location.hostname,label:location.href,attributes:{},classification:'NONE',value:null,frame_path:framePath}}, response => { if (response?.ok) { eventCount = response.eventCount || eventCount + 1; recentActions.push(describeAction('NAVIGATE', location.hostname)); renderOverlay(); } }); }); }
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
