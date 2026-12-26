const DEFAULT_BASE = 'http://127.0.0.1:8765';
let serverBase = DEFAULT_BASE;
let pollRunning = false;
let pollGeneration = 0;
let lastDiscoverAt = 0;

async function loadServerBase() {
  const s = await chrome.storage.local.get(['serverBase']);
  if (s.serverBase) serverBase = s.serverBase.replace(/\/$/, '');
}
const readyPromise = loadServerBase();

function sleep(ms) {
  return new Promise(r => setTimeout(r, ms));
}

async function probeBase(base, timeoutMs = 1200) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const r = await fetch(`${base}/api/health`, { cache: 'no-store', signal: ctrl.signal });
    if (!r.ok) return false;
    const j = await r.json();
    return !!(j && j.ok && j.name === 'VideoNotes');
  } catch (e) {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

async function discoverServerBase() {
  await readyPromise;
  if (await probeBase(serverBase, 1200)) return true;
  const found = [];
  for (let port = 8765; port <= 8774; port++) {
    const b = `http://127.0.0.1:${port}`;
    if (b === serverBase) continue;
    if (await probeBase(b, 900)) found.push(b);
  }
  if (found.length) {
    serverBase = found[0];
    await chrome.storage.local.set({ serverBase });
    return true;
  }
  return false;
}

chrome.alarms.create('vnKeepAlive', { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener((a) => {
  if (a.name === 'vnKeepAlive' && !pollRunning) startPolling();
});

async function startPolling() {
  if (pollRunning) return;
  pollRunning = true;
  await readyPromise;
  const gen = ++pollGeneration;
  while (pollRunning && gen === pollGeneration) {
    try {
      const r = await fetch(`${serverBase}/api/events?timeout=25`, { cache: 'no-store' });
      if (r.ok) {
        const data = await r.json();
        if (data && data.event && data.event.action) {
          await dispatchAction(data.event.action);
        }
      } else {
        if (Date.now() - lastDiscoverAt > 15000) {
          lastDiscoverAt = Date.now();
          await discoverServerBase();
        }
        await sleep(3000);
      }
    } catch (e) {
      if (Date.now() - lastDiscoverAt > 15000) {
        lastDiscoverAt = Date.now();
        await discoverServerBase();
      }
      await sleep(3500);
    }
  }
  pollRunning = false;
}

async function dispatchAction(action) {
  let tabs = [];
  try {
    const win = await chrome.windows.getLastFocused({ populate: false });
    if (win && win.id !== undefined) {
      tabs = await chrome.tabs.query({ active: true, windowId: win.id });
    }
  } catch (e) {}
  if (!tabs.length) tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  const tab = tabs && tabs[0];
  if (!tab || !tab.url) return;
  if (!/^https?:\/\//i.test(tab.url)) return;
  if (/^https?:\/\/(chrome\.google\.com\/webstore|chromewebstore\.google\.com)/i.test(tab.url)) return;

  const send = () => chrome.tabs.sendMessage(tab.id, { type: 'VN_TRIGGER', action });
  try {
    await send();
  } catch (e) {
    try {
      await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['content.js'] });
      await sleep(150);
      await send();
    } catch (err) {
      console.warn('[VideoNotes] cannot reach tab content script:', err);
    }
  }
}

chrome.runtime.onStartup.addListener(() => { readyPromise.then(() => discoverServerBase()).then(startPolling); });
chrome.runtime.onInstalled.addListener(() => { readyPromise.then(() => discoverServerBase()).then(startPolling); });
readyPromise.then(() => discoverServerBase()).then(startPolling);

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg && msg.type === 'API') {
    (async () => {
      await readyPromise;
      try {
        const opts = { method: msg.method || 'GET', headers: { 'Content-Type': 'application/json' } };
        if (msg.body !== undefined && msg.body !== null && opts.method !== 'GET') {
          opts.body = JSON.stringify(msg.body);
        }
        let r = await fetch(serverBase + msg.path, opts);
        if (!r.ok && msg.method !== 'POST') {
          await discoverServerBase();
          r = await fetch(serverBase + msg.path, opts);
        }
        const text = await r.text();
        let data;
        try { data = JSON.parse(text); } catch (e) { data = text; }
        sendResponse({ ok: r.ok, status: r.status, data });
      } catch (e) {
        if (Date.now() - lastDiscoverAt > 15000) {
          lastDiscoverAt = Date.now();
          discoverServerBase();
        }
        sendResponse({ ok: false, error: '未连接到本地服务，请确认「帧记 VideoNotes」桌面应用已启动。' });
      }
    })();
    return true;
  }
  if (msg && msg.type === 'CAPTURE_TAB_FALLBACK') {
    (async () => {
      try {
        const windowId = sender.tab ? sender.tab.windowId : chrome.windows.WINDOW_ID_CURRENT;
        const dataUrl = await chrome.tabs.captureVisibleTab(windowId, { format: 'jpeg', quality: 95 });
        sendResponse({ ok: true, dataUrl });
      } catch (e) {
        sendResponse({ ok: false, error: String(e) });
      }
    })();
    return true;
  }
  if (msg && msg.type === 'SET_SERVER_BASE') {
    (async () => {
      serverBase = String(msg.serverBase || DEFAULT_BASE).replace(/\/$/, '');
      await chrome.storage.local.set({ serverBase });
      pollGeneration++;
      pollRunning = false;
      setTimeout(startPolling, 200);
      sendResponse({ ok: true, serverBase });
    })();
    return true;
  }
  if (msg && msg.type === 'GET_SERVER_BASE') {
    (async () => {
      await readyPromise;
      sendResponse({ serverBase });
    })();
    return true;
  }
});
