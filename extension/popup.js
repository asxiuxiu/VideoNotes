let currentBase = 'http://127.0.0.1:8765';

function bg(msg) {
  return new Promise(resolve => chrome.runtime.sendMessage(msg, r => resolve(r || { ok: false })));
}

async function refresh() {
  const r = await bg({ type: 'GET_SERVER_BASE' });
  currentBase = (r && r.serverBase) || currentBase;
  document.getElementById('baseInput').value = currentBase;
  const res = await bg({ type: 'API', method: 'GET', path: '/api/health' });
  const box = document.getElementById('statusBox');
  if (res && res.ok && res.data && res.data.ok) {
    box.textContent = '本地服务已连接 (端口 ' + res.data.port + ')。扩展已就绪，在视频页按快捷键即可记录。';
    box.style.color = '#6ee7a0';
  } else {
    box.textContent = '未连接到本地服务：请先打开「帧记 VideoNotes」桌面应用。';
    box.style.color = '#ff8a80';
  }
}

document.getElementById('saveBtn').onclick = async () => {
  const v = document.getElementById('baseInput').value.trim().replace(/\/$/, '');
  await bg({ type: 'SET_SERVER_BASE', serverBase: v || 'http://127.0.0.1:8765' });
  setTimeout(refresh, 300);
};

document.getElementById('openSettingsBtn').onclick = async () => {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tabs[0]) {
    await chrome.tabs.create({ url: currentBase + '/settings' });
  }
  window.close();
};

document.getElementById('toggleNotesBtn').onclick = async () => {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tabs[0]) {
    try {
      await chrome.tabs.sendMessage(tabs[0].id, { type: 'VN_TRIGGER', action: 'panel' });
    } catch (e) {
      alert('当前页面未加载扩展内容脚本，请先刷新视频网页。');
    }
  }
  window.close();
};

refresh();
