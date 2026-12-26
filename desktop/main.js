const { app, BrowserWindow, Tray, Menu, globalShortcut, ipcMain, dialog, shell, clipboard, nativeImage, screen } = require('electron');
const path = require('path');
const fs = require('fs');
const net = require('net');
const os = require('os');
const { spawn, spawnSync } = require('child_process');

const PROJECT_ROOT = path.resolve(__dirname, '..');
const BACKEND_ROOT = PROJECT_ROOT;

function getBundledBackendExe() {
  if (!app.isPackaged) return null;
  const exeName = process.platform === 'win32' ? 'VideoNotesServer.exe' : 'VideoNotesServer';
  const p = path.join(process.resourcesPath, 'backend-bin', 'VideoNotesServer', exeName);
  return fs.existsSync(p) ? p : null;
}
const START_HIDDEN = process.argv.includes('--hidden');
let preferredPort = parseInt(process.env.VIDEONOTES_PORT || '8765', 10) || 8765;
let baseUrl = `http://127.0.0.1:${preferredPort}`;
let pythonChild = null;
let backendOwned = false;
let mainWindow = null;
let popupWindow = null;
let popupSessionId = null;
let tray = null;
let hotkeyStatus = {};
let registeredHkSig = '';
let quitting = false;
let lastActionAt = 0;

const ICON_PATH = path.join(__dirname, 'icon.png');
const ICON_SMALL = path.join(__dirname, 'icon_32.png');
const EXT_FILES = ['manifest.json', 'background.js', 'content.js', 'popup.html', 'popup.js'];

app.setName('VideoNotes');

function getBundledExtensionSrc() {
  const candidates = [
    process.resourcesPath ? path.join(process.resourcesPath, 'extension') : '',
    path.join(PROJECT_ROOT, 'extension'),
  ].filter(Boolean);
  return candidates.find(p => fs.existsSync(path.join(p, 'manifest.json'))) || candidates[candidates.length - 1];
}

function syncExtensionToUserDir() {
  const src = getBundledExtensionSrc();
  const dst = path.join(app.getPath('userData'), 'extension');
  try {
    fs.mkdirSync(dst, { recursive: true });
    for (const name of EXT_FILES) {
      const s = path.join(src, name);
      if (!fs.existsSync(s)) continue;
      const buf = fs.readFileSync(s);
      const d = path.join(dst, name);
      if (!fs.existsSync(d) || !fs.readFileSync(d).equals(buf)) {
        fs.writeFileSync(d, buf);
      }
    }
  } catch (e) {}
  return dst;
}

function getPythonCandidates() {
  const out = [];
  if (process.env.VIDEONOTES_PYTHON && fs.existsSync(process.env.VIDEONOTES_PYTHON)) {
    out.push(process.env.VIDEONOTES_PYTHON);
  }
  const venvPy = process.platform === 'win32'
    ? path.join(PROJECT_ROOT, '.venv', 'Scripts', 'python.exe')
    : path.join(PROJECT_ROOT, '.venv', 'bin', 'python');
  if (fs.existsSync(venvPy)) out.push(venvPy);

  if (process.platform === 'win32') {
    try {
      const where = spawnSync('where.exe', ['python.exe'], { encoding: 'utf8', windowsHide: true });
      if (where.status === 0 && where.stdout) {
        for (const line of where.stdout.split(/\r?\n/)) {
          const p = line.trim();
          if (p && !/WindowsApps/i.test(p) && !out.includes(p)) out.push(p);
        }
      }
    } catch (e) {}
    out.push('python.exe', 'python');
  } else {
    out.push('python3', 'python');
  }
  return [...new Set(out)];
}

async function fetchJson(urlPath, method = 'GET', body = null, timeoutMs = 8000) {
  const opts = { method, headers: { 'Content-Type': 'application/json' } };
  if (body !== null) opts.body = JSON.stringify(body);
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const r = await fetch(baseUrl + urlPath, { ...opts, signal: ctrl.signal });
    const text = await r.text();
    let data;
    try { data = JSON.parse(text); } catch (e) { data = { raw: text }; }
    if (!r.ok) throw new Error((data && data.error) || `HTTP ${r.status}`);
    return data;
  } finally {
    clearTimeout(timer);
  }
}

async function isBackendAlive(port) {
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 1000);
    const r = await fetch(`http://127.0.0.1:${port}/api/health`, { signal: ctrl.signal });
    clearTimeout(timer);
    if (!r.ok) return false;
    const j = await r.json();
    return !!(j && j.ok && j.name === 'VideoNotes');
  } catch (e) {
    return false;
  }
}

function isPortFree(port) {
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.once('error', () => resolve(false));
    srv.once('listening', () => { srv.close(() => resolve(true)); });
    srv.listen(port, '127.0.0.1');
  });
}

async function findFreeBackendPort(basePort) {
  for (let p = basePort; p < basePort + 10; p++) {
    if (await isBackendAlive(p)) {
      try { await fetchJson('/api/shutdown', 'POST', {}, 1500); } catch (e) {}
      for (let i = 0; i < 20 && (await isBackendAlive(p)); i++) {
        await new Promise(r => setTimeout(r, 200));
      }
    }
    if (await isPortFree(p)) return p;
  }
  throw new Error(`端口 ${basePort}~${basePort + 9} 均被其他程序占用，请在配置文件中更换 port。`);
}

function spawnBackendProcess(pyExe, port, extDir, extSrc, cwdDir, extraArgsPrefix = null) {
  const args = extraArgsPrefix !== null
    ? [...extraArgsPrefix, '--port', String(port)]
    : [path.join(BACKEND_ROOT, 'run.py'), '--server-only', '--port', String(port)];
  const child = spawn(pyExe, args, {
    cwd: cwdDir || BACKEND_ROOT,
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'],
    env: {
      ...process.env,
      VIDEONOTES_EXTENSION_DIR: extDir,
      VIDEONOTES_EXTENSION_SRC: extSrc,
      VIDEONOTES_RESOURCE_DIR: cwdDir || BACKEND_ROOT,
    },
  });
  let errLog = '';
  const collect = (chunk) => { errLog = (errLog + String(chunk)).slice(-4000); };
  if (child.stdout) child.stdout.on('data', collect);
  if (child.stderr) child.stderr.on('data', collect);
  return { child, getLog: () => errLog };
}

async function waitBackendReady(port, childRef, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (childRef && childRef.exitCode !== null) return false;
    if (await isBackendAlive(port)) return true;
    await new Promise(r => setTimeout(r, 300));
  }
  return false;
}

function tryInstallPythonDeps(pyExe) {
  try {
    const r = spawnSync(pyExe, ['-m', 'pip', 'install', '-r', path.join(PROJECT_ROOT, 'requirements.txt')], {
      cwd: PROJECT_ROOT, encoding: 'utf8', timeout: 180000, windowsHide: true,
    });
    return r.status === 0;
  } catch (e) {
    return false;
  }
}

async function startBackend() {
  const appdata = process.platform === 'win32'
    ? process.env.APPDATA
    : (process.platform === 'darwin' ? path.join(os.homedir(), 'Library', 'Application Support') : (process.env.XDG_CONFIG_HOME || path.join(os.homedir(), '.config')));
  const cfgFile = path.join(appdata || '', 'VideoNotes', 'config.json');
  if (fs.existsSync(cfgFile)) {
    try {
      const c = JSON.parse(fs.readFileSync(cfgFile, 'utf8'));
      if (c.port) preferredPort = parseInt(c.port, 10) || preferredPort;
    } catch (e) {}
  }

  const extSrc = getBundledExtensionSrc();
  const extDir = syncExtensionToUserDir();
  const chosenPort = await findFreeBackendPort(preferredPort);
  preferredPort = chosenPort;
  baseUrl = `http://127.0.0.1:${chosenPort}`;

  const bundledExe = getBundledBackendExe();
  if (bundledExe) {
    const proc = spawnBackendProcess(bundledExe, chosenPort, extDir, extSrc, path.dirname(bundledExe), []);
    const ok = await waitBackendReady(chosenPort, proc.child, 25000);
    if (ok) {
      pythonChild = proc.child;
      backendOwned = true;
      pythonChild.on('exit', () => { pythonChild = null; });
      return true;
    }
    try { proc.child.kill(); } catch (e) {}
    throw new Error('内置后端服务启动失败（可反馈 Issue 附带日志）：\n' + (proc.getLog() || '无错误输出，超时未就绪'));
  }

  const candidates = getPythonCandidates();
  let installedAttempted = false;
  const errors = [];

  for (const pyExe of candidates) {
    let proc = spawnBackendProcess(pyExe, chosenPort, extDir, extSrc);
    let exited = false;
    proc.child.on('exit', () => { exited = true; if (pythonChild === proc.child) pythonChild = null; });
    const ok = await waitBackendReady(chosenPort, proc.child, 12000);
    if (ok) {
      pythonChild = proc.child;
      backendOwned = true;
      pythonChild.on('exit', () => { pythonChild = null; });
      return true;
    }
    try { proc.child.kill(); } catch (e) {}
    const logTail = proc.getLog().slice(-500);
    errors.push(`${pyExe}: ${logTail || (exited ? '进程提前退出' : '启动超时')}`);

    if (!installedAttempted) {
      installedAttempted = true;
      if (tryInstallPythonDeps(pyExe)) {
        proc = spawnBackendProcess(pyExe, chosenPort, extDir, extSrc);
        const ok2 = await waitBackendReady(chosenPort, proc.child, 15000);
        if (ok2) {
          pythonChild = proc.child;
          backendOwned = true;
          pythonChild.on('exit', () => { pythonChild = null; });
          return true;
        }
        try { proc.child.kill(); } catch (e) {}
        errors.push(`${pyExe} 安装依赖后重试仍失败`);
      }
    }
  }

  throw new Error(
    '本地后台服务启动失败。\n\n请先安装 Python 3.10+ 和依赖：\n' +
    '1. Windows 可在 python.org 下载 Python（勾选 Add to PATH）；macOS 用 brew install python；Ubuntu 用 apt install python3。\n' +
    '2. 在项目目录运行：python -m pip install -r requirements.txt\n\n' +
    '详细信息：\n' + errors.slice(0, 2).join('\n')
  );
}

async function stopBackend() {
  globalShortcut.unregisterAll();
  if (backendOwned) {
    try { await fetchJson('/api/shutdown', 'POST', {}, 2000); } catch (e) {}
    if (pythonChild) {
      try { pythonChild.kill(); } catch (e) {}
      if (process.platform === 'win32' && pythonChild.pid) {
        try { spawn('taskkill', ['/PID', String(pythonChild.pid), '/T', '/F'], { windowsHide: true }); } catch (e) {}
      }
    }
  }
}

function toAccelerator(spec) {
  const parts = String(spec || '').split('+').map(s => s.trim().toLowerCase()).filter(Boolean);
  const out = [];
  for (const p of parts) {
    if (p === 'ctrl' || p === 'control') out.push('Control');
    else if (p === 'alt') out.push('Alt');
    else if (p === 'shift') out.push('Shift');
    else if (['win', 'meta', 'super', 'cmd'].includes(p)) out.push(process.platform === 'darwin' ? 'Command' : 'Super');
    else if (p.length === 1) out.push(p.toUpperCase());
    else if (/^f\d{1,2}$/.test(p)) out.push(p.toUpperCase());
    else if (p === 'space') out.push('Space');
    else if (p === 'esc') out.push('Escape');
    else out.push(p[0].toUpperCase() + p.slice(1));
  }
  return out.join('+');
}

function registerHotkeysFromConfig(cfg) {
  globalShortcut.unregisterAll();
  hotkeyStatus = {};
  const hk = (cfg && cfg.hotkeys) || {};
  registeredHkSig = JSON.stringify(hk);
  for (const [action, spec] of Object.entries(hk)) {
    if (!spec) {
      hotkeyStatus[action] = { spec: spec || '', ok: false, error: '未设置' };
      continue;
    }
    const accel = toAccelerator(spec);
    try {
      const ok = globalShortcut.register(accel, () => { onGlobalHotkey(action); });
      hotkeyStatus[action] = { spec, ok, error: ok ? '' : '系统注册失败：该快捷键已被其他软件占用，请换一组' };
    } catch (e) {
      hotkeyStatus[action] = { spec, ok: false, error: String(e.message || e) };
    }
  }
  return hotkeyStatus;
}

async function onGlobalHotkey(action) {
  const now = Date.now();
  if (now - lastActionAt < 400) return;
  lastActionAt = now;
  try {
    const ctx = await fetchJson('/api/context', 'GET', null, 3000);
    if (action === 'panel') {
      if (ctx && ctx.is_browser && ctx.ext_connected) {
        await fetchJson('/api/push_event', 'POST', { action }, 3000);
      } else {
        showMainWindow('notes');
      }
      return;
    }

    if (ctx && ctx.is_browser) {
      if (ctx.ext_connected) {
        await fetchJson('/api/push_event', 'POST', { action }, 3000);
      } else {
        showToast('看网页视频需配合帧记配套浏览器插件（见主窗口「新手引导」第 4 步）；若在看本地视频，请先切到播放器窗口', true, 3500);
      }
      return;
    }

    if (action === 'screenshot') {
      const r = await fetchJson('/api/local_capture', 'POST', { mode: 'screenshot' }, 8000);
      if (r && r.ok) showToast('已存截图到当前视频笔记', false);
      return;
    }
    if (action === 'note' || action === 'question') {
      await openNotePopup(action);
    }
  } catch (e) {
    showToast('操作未完成：' + String(e.message || e).slice(0, 90), true, 3000);
  }
}

function showToast(message, isError = false, durationMs = 1800) {
  const display = screen.getPrimaryDisplay().workAreaSize;
  const w = 420, h = 88;
  const win = new BrowserWindow({
    width: w, height: h, x: display.width - w - 32, y: display.height - h - 40,
    frame: false, alwaysOnTop: true, skipTaskbar: true, resizable: false,
    focusable: false, transparent: true, show: false,
  });
  const bg = isError ? '#3b2226' : '#1c2b23';
  const border = isError ? '#ff7b72' : '#5ee08a';
  const color = isError ? '#ffb3ab' : '#9ff0b6';
  const html = `<html><body style="margin:0;background:${bg};border:1.5px solid ${border};border-radius:12px;color:${color};font-family:'Microsoft YaHei UI',system-ui,sans-serif;font-size:13px;padding:12px 16px;box-sizing:border-box;height:100vh;display:flex;align-items:center;line-height:1.45">${escapeHtml(message)}</body></html>`;
  win.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(html));
  win.once('ready-to-show', () => win.showInactive());
  setTimeout(() => { if (!win.isDestroyed()) win.close(); }, durationMs);
}

function escapeHtml(s) {
  return String(s || '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

async function openNotePopup(mode) {
  if (popupWindow && !popupWindow.isDestroyed()) {
    popupWindow.focus();
    return;
  }
  const session = await fetchJson('/api/popup/begin', 'POST', { mode }, 15000);
  popupSessionId = session.session_id;

  const workArea = screen.getPrimaryDisplay().workAreaSize;
  const width = 420, height = 700;
  popupWindow = new BrowserWindow({
    width, height,
    x: Math.max(20, workArea.width - width - 48),
    y: Math.max(20, Math.round(workArea.height * 0.08)),
    frame: false,
    alwaysOnTop: true,
    skipTaskbar: true,
    resizable: true,
    maximizable: false,
    fullscreenable: false,
    autoHideMenuBar: true,
    backgroundColor: '#181d2a',
    icon: ICON_PATH,
    show: false,
  });
  popupWindow.setMenuBarVisibility(false);
  popupWindow.loadURL(`${baseUrl}/popup?session=${encodeURIComponent(session.session_id)}`);
  popupWindow.once('ready-to-show', () => {
    if (popupWindow && !popupWindow.isDestroyed()) popupWindow.show();
  });

  popupWindow.on('closed', () => {
    const sid = popupSessionId;
    popupWindow = null;
    popupSessionId = null;
    if (sid) {
      fetchJson('/api/popup/close', 'POST', { session_id: sid, resume: true }, 4000).catch(() => {});
    }
  });
}

function buildTrayMenu() {
  const cfgFetcher = async (fn) => { try { await fn(); } catch (e) {} };
  return Menu.buildFromTemplate([
    { label: '打开帧记工作台', click: () => showMainWindow('home') },
    { label: '新手引导与使用说明', click: () => showMainWindow('guide') },
    { label: '笔记速查', click: () => showMainWindow('notes') },
    { type: 'separator' },
    { label: 'AI 批量解答所有疑问', click: () => cfgFetcher(async () => {
      showMainWindow('ai');
      mainWindow && mainWindow.webContents.send('navigate-tab', 'ai');
    }) },
    { label: '打开笔记保存目录', click: () => cfgFetcher(async () => {
      const r = await fetchJson('/api/config');
      const nd = r && r.config && r.config.notes_dir;
      if (nd) shell.openPath(nd);
      else showMainWindow('settings');
    }) },
    { type: 'separator' },
    { label: '退出帧记 VideoNotes', click: () => app.quit() },
  ]);
}

function createTray() {
  const img = nativeImage.createFromPath(ICON_SMALL).resize({ width: 18, height: 18 });
  tray = new Tray(img);
  tray.setToolTip('帧记 VideoNotes');
  tray.setContextMenu(buildTrayMenu());
  tray.on('click', () => showMainWindow('home'));
}

function showMainWindow(tab) {
  if (!mainWindow || mainWindow.isDestroyed()) {
    createMainWindow(true);
    if (tab) {
      mainWindow.webContents.once('did-finish-load', () => {
        if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send('navigate-tab', tab);
      });
    }
    return;
  }
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.show();
  mainWindow.focus();
  if (tab) mainWindow.webContents.send('navigate-tab', tab);
}

function createMainWindow(showOnReady = true) {
  mainWindow = new BrowserWindow({
    width: 1380,
    height: 880,
    minWidth: 1060,
    minHeight: 680,
    backgroundColor: '#0f1420',
    icon: ICON_PATH,
    autoHideMenuBar: true,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });
  mainWindow.setMenuBarVisibility(false);
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) {
      shell.openExternal(url);
      return { action: 'deny' };
    }
    return { action: 'allow' };
  });
  mainWindow.on('closed', () => { mainWindow = null; });
  mainWindow.once('ready-to-show', () => {
    if (showOnReady && mainWindow && !mainWindow.isDestroyed()) mainWindow.show();
  });
  mainWindow.loadURL(`${baseUrl}/`);
}

function findBrowserExe(kind) {
  const names = {
    chrome: { exe: 'chrome.exe', macApp: 'Google Chrome', bin: 'google-chrome', rel: 'Google\\Chrome\\Application\\chrome.exe' },
    edge: { exe: 'msedge.exe', macApp: 'Microsoft Edge', bin: 'microsoft-edge', rel: 'Microsoft\\Edge\\Application\\msedge.exe' },
    brave: { exe: 'brave.exe', macApp: 'Brave Browser', bin: 'brave-browser', rel: 'BraveSoftware\\Brave-Browser\\Application\\brave.exe' },
  }[kind];
  if (!names) return null;
  if (process.platform === 'win32') {
    const roots = [process.env['ProgramFiles'], process.env['ProgramFiles(x86)'], process.env['LOCALAPPDATA']].filter(Boolean);
    for (const r of roots) {
      const p = path.join(r, names.rel);
      if (fs.existsSync(p)) return p;
    }
    try {
      const w = spawnSync('where.exe', [names.exe], { encoding: 'utf8', windowsHide: true });
      if (w.status === 0 && w.stdout.trim()) return w.stdout.trim().split(/\r?\n/)[0];
    } catch (e) {}
    return null;
  }
  if (process.platform === 'darwin') {
    return fs.existsSync(`/Applications/${names.macApp}.app`) ? names.macApp : null;
  }
  for (const b of [names.bin, kind === 'chrome' ? 'chromium' : names.bin, kind === 'chrome' ? 'chromium-browser' : names.bin]) {
    try {
      const w = spawnSync('which', [b], { encoding: 'utf8' });
      if (w.status === 0 && w.stdout.trim()) return w.stdout.trim().split(/\r?\n/)[0];
    } catch (e) {}
  }
  return null;
}

async function openBrowserExtensionsPage(kind = 'auto') {
  const order = kind === 'auto' ? ['chrome', 'edge', 'brave'] : [kind];
  const chosen = order.find(k => findBrowserExe(k)) || null;
  if (!chosen) {
    return { ok: false, error: '未找到对应浏览器，请手动在浏览器地址栏输入扩展管理页地址' };
  }
  const schemeUrl = { chrome: 'chrome://extensions', edge: 'edge://extensions', brave: 'brave://extensions' }[chosen];
  try {
    if (process.platform === 'darwin') {
      const macApp = { chrome: 'Google Chrome', edge: 'Microsoft Edge', brave: 'Brave Browser' }[chosen];
      spawn('open', ['-a', macApp, schemeUrl], { detached: true, stdio: 'ignore' }).unref();
    } else {
      const exe = findBrowserExe(chosen);
      if (!exe) return { ok: false, error: '找不到对应浏览器程序' };
      spawn(exe, [schemeUrl], { detached: true, stdio: 'ignore', windowsHide: true }).unref();
    }
    return { ok: true, browser: chosen, url: schemeUrl };
  } catch (e) {
    return { ok: false, error: String(e.message || e) };
  }
}

function getAutoStartEnabled() {
  if (process.platform === 'linux') {
    const p = path.join(os.homedir(), '.config', 'autostart', 'videonotes.desktop');
    return fs.existsSync(p);
  }
  try { return app.getLoginItemSettings().openAtLogin; } catch (e) { return false; }
}

function setAutoStartEnabled(enabled) {
  if (process.platform === 'linux') {
    const p = path.join(os.homedir(), '.config', 'autostart', 'videonotes.desktop');
    if (enabled) {
      fs.mkdirSync(path.dirname(p), { recursive: true });
      const execArgs = app.isPackaged ? `"${process.execPath}"` : `"${process.execPath}" "${PROJECT_ROOT}"`;
      fs.writeFileSync(p, `[Desktop Entry]\nType=Application\nName=VideoNotes\nExec=${execArgs} --hidden\nX-GNOME-Autostart-enabled=true\n`, 'utf8');
    } else if (fs.existsSync(p)) {
      fs.unlinkSync(p);
    }
    return getAutoStartEnabled() === !!enabled;
  }
  app.setLoginItemSettings({
    openAtLogin: !!enabled,
    path: process.execPath,
    args: [...(app.isPackaged ? [] : [PROJECT_ROOT]), '--hidden'],
  });
  return true;
}

function setupIpc() {
  ipcMain.handle('choose-directory', async (_e, defaultPath) => {
    const r = await dialog.showOpenDialog(mainWindow || BrowserWindow.getFocusedWindow(), {
      title: '选择文件夹',
      defaultPath: defaultPath || undefined,
      properties: ['openDirectory', 'createDirectory'],
    });
    return (!r.canceled && r.filePaths && r.filePaths[0]) ? r.filePaths[0] : null;
  });
  ipcMain.handle('choose-file', async (_e, defaultPath) => {
    const isWin = process.platform === 'win32';
    const r = await dialog.showOpenDialog(mainWindow || BrowserWindow.getFocusedWindow(), {
      title: '选择可执行文件',
      defaultPath: defaultPath || undefined,
      properties: ['openFile'],
      filters: isWin ? [{ name: '可执行程序', extensions: ['exe'] }] : [],
    });
    return (!r.canceled && r.filePaths && r.filePaths[0]) ? r.filePaths[0] : null;
  });
  ipcMain.handle('open-external', async (_e, url) => {
    if (/^https?:\/\//i.test(url)) await shell.openExternal(url);
  });
  ipcMain.handle('open-path', async (_e, p) => {
    if (p) await shell.openPath(p);
  });
  ipcMain.handle('show-item-in-folder', async (_e, p) => {
    if (p && fs.existsSync(p)) shell.showItemInFolder(p);
    return true;
  });
  ipcMain.handle('open-extensions-page', async (_e, browser) => openBrowserExtensionsPage(browser || 'auto'));
  ipcMain.handle('get-autostart', async () => getAutoStartEnabled());
  ipcMain.handle('set-autostart', async (_e, enabled) => {
    try { return { ok: true, enabled: setAutoStartEnabled(enabled) }; }
    catch (e) { return { ok: false, error: String(e.message || e) }; }
  });
  ipcMain.handle('copy-text', async (_e, text) => {
    clipboard.writeText(String(text || ''));
    return true;
  });
  ipcMain.handle('reload-hotkeys', async () => {
    const r = await fetchJson('/api/config');
    return registerHotkeysFromConfig(r.config || {});
  });
  ipcMain.handle('get-hotkey-status', async () => hotkeyStatus);
  ipcMain.handle('test-open-popup', async (_e, mode) => {
    try { await openNotePopup(mode || 'note'); return { ok: true }; }
    catch (e) { return { ok: false, error: String(e.message || e) }; }
  });
  ipcMain.handle('is-electron', async () => true);
  ipcMain.on('close-popup-window', () => {
    if (popupWindow && !popupWindow.isDestroyed()) popupWindow.close();
  });
  ipcMain.on('set-popup-height', (_e, h) => {
    if (popupWindow && !popupWindow.isDestroyed()) {
      const clamped = Math.max(500, Math.min(860, Math.round(Number(h) || 680)));
      popupWindow.setContentSize(420, clamped);
    }
  });
}

function handleProtocolUrl(raw) {
  try {
    const u = new URL(raw);
    if (u.protocol !== 'potnote:') return;
    const params = new URLSearchParams(u.search);
    if (!params.get('type')) params.set('type', 'local');
    fetch(`${baseUrl}/jump?${params.toString()}`).catch(() => {});
  } catch (e) {}
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', (_e, argv) => {
    const proto = (argv || []).find(a => typeof a === 'string' && a.startsWith('potnote://'));
    if (proto) handleProtocolUrl(proto);
    else showMainWindow('home');
  });
  app.on('open-url', (e, url) => {
    if (url && url.startsWith('potnote://')) { e.preventDefault(); handleProtocolUrl(url); }
  });

  app.whenReady().then(async () => {
    setupIpc();
    let splash = null;
    if (!START_HIDDEN) {
      splash = new BrowserWindow({
        width: 520, height: 320, frame: false, resizable: false, center: true,
        backgroundColor: '#0f1420', alwaysOnTop: true,
      });
      splash.setMenuBarVisibility(false);
      splash.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(
        `<html><body style="margin:0;background:#0f1420;color:#e8ecf5;font-family:'Microsoft YaHei UI',sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;height:100vh"><div style="font-size:24px;font-weight:700;margin-bottom:12px">帧记 VideoNotes</div><div style="color:#8fa0c4;font-size:14px">正在启动本地服务与桌面环境，请稍候…</div></body></html>`
      ));
    }

    try {
      await startBackend();
      const cfg = await fetchJson('/api/config');
      registerHotkeysFromConfig(cfg.config || {});
      if (cfg.config && cfg.config.jump_scheme === 'potnote') {
        try {
          if (app.isPackaged) app.setAsDefaultProtocolClient('potnote');
          else app.setAsDefaultProtocolClient('potnote', process.execPath, [PROJECT_ROOT]);
        } catch (e) {}
      }
      createTray();
      if (!START_HIDDEN) {
        createMainWindow(true);
        if (splash) mainWindow.once('ready-to-show', () => { if (!splash.isDestroyed()) splash.destroy(); });
      }
      if (splash) setTimeout(() => { if (!splash.isDestroyed()) splash.destroy(); }, 4000);

      setInterval(async () => {
        if (quitting || !backendOwned) return;
        try {
          const r = await fetchJson('/api/config', 'GET', null, 2500);
          const sig = JSON.stringify((r && r.config && r.config.hotkeys) || {});
          if (sig !== registeredHkSig) registerHotkeysFromConfig(r.config || {});
        } catch (e) {}
      }, 5000);
    } catch (e) {
      const html = `<html><body style="margin:0;background:#1c1520;color:#ffd0d0;font-family:'Microsoft YaHei UI',sans-serif;padding:32px;box-sizing:border-box"><h3>启动失败</h3><div style="font-size:13px;line-height:1.7;white-space:pre-wrap">${escapeHtml(e.message || String(e))}</div></body></html>`;
      if (splash && !splash.isDestroyed()) splash.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(html));
      else if (START_HIDDEN) dialog.showErrorBox('帧记启动失败', e.message || String(e));
    }

    app.on('activate', () => showMainWindow('home'));
  });

  app.on('before-quit', (e) => {
    if (!quitting) {
      e.preventDefault();
      quitting = true;
      if (popupWindow && !popupWindow.isDestroyed()) popupWindow.destroy();
      stopBackend().finally(() => { app.quit(); });
    }
  });

  app.on('window-all-closed', () => {
    // Keep running in system tray; quit via tray menu or Cmd/Ctrl+Q
  });
}
