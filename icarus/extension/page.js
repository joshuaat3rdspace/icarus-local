// Runs in the isolated extension world, top frame only. Never evaluate page or model code.
export function pageStep(request) {
  if (window !== top || location.protocol !== 'https:' || location.origin !== request.origin ||
      document.visibilityState !== 'visible' || location.username || location.password) return null;
  const clean = (s, n) => String(s || '').replace(/[\p{C}\s]+/gu,' ').trim().slice(0,n);
  const sensitive = /password|passcode|passphrase|secret|auth[ -]?token|api[ -]?key|recovery|one[ -]?time|verification code|credit card|card number|payment|cvv|cvc|\bpin\b|security code/i;
  const privateField = 'input[type=password],input[autocomplete*=password],input[autocomplete*=cc-],input[autocomplete*=one-time-code]';
  const visible = el => {
    const r = el.getBoundingClientRect(), style = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight &&
      r.right > 0 && r.left < innerWidth && style.visibility === 'visible' && Number(style.opacity) > 0 &&
      !el.closest('[hidden],[inert],[aria-hidden=true]');
  };
  if (!document.body || Array.from(document.querySelectorAll(privateField)).some(visible)) return null;
  const describe = el => {
    if (!el?.isConnected || !visible(el) || el.matches(':disabled,[aria-disabled=true]') ||
        el.closest('form:has(input[type=password]),[contenteditable]')) return null;
    const tag = el.localName;
    if (tag === 'input' && !['text','search'].includes(el.type)) return null;
    if (tag === 'a' && (el.protocol !== 'https:' || el.download || el.username || el.password)) return null;
    const label = clean(el.getAttribute('aria-label') || el.labels?.[0]?.innerText ||
      (tag === 'input' || tag === 'textarea' ? el.placeholder : el.innerText) || el.title, 160);
    if (!label || sensitive.test([label,el.id,el.name,el.autocomplete].join(' ')) ||
        /^cc-|^(?:tel|email|address|username|current-password|new-password|one-time-code)/i.test(el.autocomplete || '')) return null;
    const r = el.getBoundingClientRect();
    const x = (Math.max(0,r.left)+Math.min(innerWidth,r.right))/2;
    const y = (Math.max(0,r.top)+Math.min(innerHeight,r.bottom))/2;
    const hit = document.elementFromPoint(x,y);
    if (!hit || !el.contains(hit)) return null;
    return {kind:tag,label,href:el.href || '',form:el.form?.action || '',type:el.type || '',
      x:Math.round(x), y:Math.round(y)};
  };
  const key = '__icarusSelection';
  if (request.mode === 'read') {
    const token = crypto.randomUUID(), refs = new Map(), controls = [];
    for (const el of Array.from(document.querySelectorAll('a[href],button,input,textarea,[role=button]')).slice(0,1500)) {
      const info = describe(el);
      if (!info) continue;
      const id = refs.size + 1;
      refs.set(id,{el,info});
      controls.push({id,kind:info.kind,label:info.label});
      if (refs.size === 80) break;
    }
    // Visible text nodes only. Avoid DOM values, HTML, URLs, hidden text and contenteditable.
    const it = document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
    let text = '', visited = 0;
    while (it.nextNode() && ++visited < 5000 && text.length < 9000) {
      const el = it.currentNode.parentElement;
      if (!el || el.closest('script,style,form,input,select,textarea,option,[contenteditable],code,pre,noscript') || !visible(el)) continue;
      const value = clean(it.currentNode.nodeValue, 1200);
      if (value && !sensitive.test(value)) text += value.replace(/https?:\/\/\S+|[A-Za-z0-9+_=-]{36,}/g,'[omitted]') + ' ';
    }
    globalThis[key] = {token,refs,href:location.href,expiry:Date.now()+180000};
    return {token,page:{origin:location.origin,title:clean(document.title,200),text:text.slice(0,9000),controls}};
  }
  const saved = globalThis[key];
  if (!saved || request.token !== saved.token || saved.href !== location.href || Date.now() > saved.expiry) return null;
  if (request.mode === 'check') return true;
  delete globalThis[key];
  if (request.mode !== 'apply') return null;
  const {kind,id,text} = request.action;
  if (kind === 'scroll' && id === 0 && ['up','down'].includes(text)) {
    window.scrollBy(0, Math.round(innerHeight * (text === 'down' ? 0.8 : -0.8)));
    return true;
  }
  const ref = saved.refs.get(id);
  if (!ref || JSON.stringify(describe(ref.el)) !== JSON.stringify(ref.info)) return null;
  if (kind === 'click' && text === '') ref.el.click();
  else if (kind === 'fill' && ['input','textarea'].includes(ref.info.kind) && !ref.el.readOnly &&
           !ref.el.value && text && text.length <= 1000 && !sensitive.test(text)) {
    ref.el.value = text;
    ref.el.dispatchEvent(new Event('input',{bubbles:true}));
  } else return null;
  return true;
}
