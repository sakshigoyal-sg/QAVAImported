(() => {
  if (globalThis.__infoBeansRecorderInstalled) return;
  globalThis.__infoBeansRecorderInstalled = true;
  let active = false;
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
  const send = (kind, element, value = null) => {
    if (!active) return;
    const fieldName = label(element) || element.innerText?.trim() || element.type || '';
    const sensitive = /password|passwd|secret|token|authorization|cookie|api.?key|session/i.test(fieldName) || element.type === 'password';
    chrome.runtime.sendMessage({type:'CAPTURE_EVENT',event:{kind,title:document.title,url:location.href,ui_profile:'AUTO',role:role(element),name:(element.innerText?.trim() || element.getAttribute?.('aria-label') || '').slice(0,200),label:label(element).slice(0,200),attributes:safeAttributes(element),field_type:element.type || '',classification:sensitive?'SENSITIVE_REDACTED':(value === null?'NONE':'CONSTANT'),value:sensitive?null:value}});
  };
  chrome.runtime.onMessage.addListener(message => {
    if (message.type === 'RECORDER_START') { active = true; chrome.runtime.sendMessage({type:'CAPTURE_NAVIGATION',event:{kind:'NAVIGATE',title:document.title,url:location.href,ui_profile:'AUTO',role:'page',name:location.hostname,label:location.href,attributes:{},classification:'NONE',value:null}}); }
    if (message.type === 'RECORDER_STOP') active = false;
  });
  document.addEventListener('click', event => { const element=event.target.closest('button,a,[role="button"],[role="option"],[role="row"]'); if(element)send('CLICK',element); }, true);
  document.addEventListener('change', event => { const element=event.target;if(!element.matches('input,textarea,select,[role="combobox"]'))return;const kind=element.matches('select,[role="combobox"]')?'SELECT_VALUE':'ENTER_TEXT';const value=element.matches('input[type="checkbox"],input[type="radio"]')?String(element.checked):element.value;send(kind,element,value); }, true);
})();
