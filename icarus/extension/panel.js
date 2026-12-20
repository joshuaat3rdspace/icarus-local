import {pageStep} from './page.js';
const byId = id => document.getElementById(id);
const status = message => {byId('status').textContent = message;};
const host = 'local.icarus.bridge';
let port, pending, selection, serial = 0, idleTimer;
function disconnect() {
  clearTimeout(idleTimer);
  const channel = port;
  port = null;
  channel?.disconnect();
  if (pending) pending.reject(new Error('Connection closed'));
  pending = null;
}
function request(message) {
  if (pending) throw new Error('Busy');
  if (!port) {
    const channel = chrome.runtime.connectNative(host);
    port = channel;
    channel.onDisconnect.addListener(() => {
      void chrome.runtime.lastError;
      if (port === channel) disconnect();
    });
    channel.onMessage.addListener(value => {
      if (channel !== port) return;
      pending?.resolve(value);
      pending = null;
      clearTimeout(idleTimer);
      idleTimer = setTimeout(disconnect, 120000);
    });
  }
  clearTimeout(idleTimer);
  idleTimer = setTimeout(disconnect, 300000);
  return new Promise((resolve,reject) => {pending = {resolve,reject}; port.postMessage(message);});
}
function reset() {
  selection = null;
  byId('proposal').hidden = true;
  byId('detail').textContent = '';
}
function clear() {
  serial++;
  disconnect();
  reset();
  byId('result').hidden = true;
  byId('answer').textContent = byId('prompt').value = '';
  byId('origin').textContent = 'Current tab';
  byId('vision').checked = false;
  byId('ask').disabled = false;
  status('Ready for an HTTPS tab. Click the toolbar icon on the page first.');
}
async function active(expected) {
  const [tab] = await chrome.tabs.query({active:true,currentWindow:true});
  if (!tab || !tab.id || tab.incognito || tab.pendingUrl || !tab.url?.startsWith('https://')) throw Error();
  const url = new URL(tab.url);
  if (url.username || url.password || (expected &&
    (tab.id !== expected.id || tab.windowId !== expected.windowId || tab.url !== expected.url))) throw Error();
  return {id:tab.id,windowId:tab.windowId,url:tab.url,origin:url.origin};
}
async function inject(tab, mode, action) {
  await active(tab);
  const target = {tabId:tab.id};
  if (tab.doc) target.documentIds = [tab.doc];
  const [row] = await chrome.scripting.executeScript({target,world:'ISOLATED',func:pageStep,
    args:[{mode,origin:tab.origin,token:tab.token || null,action:action || null}]});
  if (!row?.result || !row.documentId || row.frameId !== 0 || (tab.doc && row.documentId !== tab.doc)) throw Error();
  return row;
}
async function ask() {
  const prompt = byId('prompt').value.trim();
  if (!prompt) {byId('prompt').focus();return;}
  const vision = byId('vision').checked;
  byId('vision').checked = false;
  byId('ask').disabled = true;
  byId('answer').textContent = '';
  byId('result').hidden = true;
  reset();
  const run = ++serial;
  let step = 'page';
  try {
    const tab = await active();
    byId('origin').textContent = tab.origin;
    status('Reading the visible page…');
    const row = await inject(tab,'read');
    const {page,token} = row.result;
    tab.doc = row.documentId;
    tab.token = token;
    const message = {type:'ask',prompt,page};
    if (vision) {
      await inject(tab,'check');
      message.screenshot = await chrome.tabs.captureVisibleTab(tab.windowId,{format:'jpeg',quality:82});
      await inject(tab,'check');
    }
    if (run !== serial) return;
    step = 'model';
    status('Thinking on this Mac…');
    const reply = await request(message);
    if (run !== serial) return;
    if (reply.type !== 'result' || typeof reply.answer !== 'string') throw Error();
    step = 'stale';
    await inject(tab,'check');
    if (run !== serial) return;
    byId('answer').textContent = reply.answer;
    byId('result').hidden = false;
    status('Reviewed locally. No action taken.');
    if (reply.action) {
      const {kind,id,text} = reply.action;
      const control = page.controls.find(item => item.id === id);
      if (!['fill','click','scroll'].includes(kind) || typeof text !== 'string' ||
        (kind !== 'scroll' && !control)) throw Error();
      selection = {tab,action:reply.action};
      byId('detail').textContent = [tab.origin,kind.toUpperCase(),control?.label,text].filter(Boolean).join('\n');
      byId('proposal').hidden = false;
    }
  } catch {
    if (run !== serial) return;
    reset();
    status(step === 'page' ? 'Use the toolbar icon on an HTTPS page without sensitive fields.' :
      step === 'stale' ? 'Page changed. Ask again on the intended tab.' :
      'Local host unavailable or request rejected. Run icarus chrome status and try a shorter prompt.');
  } finally {if (run === serial) byId('ask').disabled = false;}
}
byId('apply').onclick = async event => {
  if (!event.isTrusted || !selection) return;
  const {tab,action} = selection;
  reset();
  try {
    await inject(tab,'apply',action);
    status('Action requested. Check the tab to verify the result.');
  } catch {status('Stopped. Check the page before retrying.');}
};
byId('cancel').onclick = () => {reset(); status('Cancelled. No action taken.');};
byId('ask').onclick = event => {if (event.isTrusted) ask();};
byId('clear').onclick = clear;
for (const [id,text] of Object.entries({summary:'Summarize the visible page in five concise bullets.',
  review:'Which claims on this page need verification? Cite the visible text.',
  next:'List the next steps described here. Take no actions.'})) {
  byId(id).onclick = () => {byId('prompt').value = text; byId('prompt').focus();};
}
chrome.tabs.onActivated.addListener(clear);
chrome.tabs.onUpdated.addListener((id,changes) => {
  if (selection?.tab.id === id && (changes.status === 'loading' || changes.url)) clear();
});
window.addEventListener('pagehide',disconnect);
