const qs = new URLSearchParams(location.search);
const sessionId = qs.get('session') || '';
let currentT = 0;
let hasImage = true;
let closed = false;
let savedInfo = null;
let aiDone = false;

async function api(path, method = 'GET', body = null) {
  const opts = { method, headers: { 'Content-Type': 'application/json' } };
  if (body !== null) opts.body = JSON.stringify(body);
  const r = await fetch(path, opts);
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status));
  return d;
}

function fmtClock(t) {
  t = Math.max(0, Math.round(t * 10) / 10);
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = (t % 60).toFixed(1).padStart(4, '0');
  return h > 0 ? `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${s}` : `${String(m).padStart(2, '0')}:${s}`;
}

function parseClock(str, fb) {
  const p = String(str).trim().split(':').map(Number);
  if (p.some(isNaN)) return fb;
  if (p.length === 3) return p[0] * 3600 + p[1] * 60 + p[2];
  if (p.length === 2) return p[0] * 60 + p[1];
  return p[0] || fb;
}

function setBusy(b, msg) {
  document.querySelectorAll('button').forEach(btn => {
    if (btn.id !== 'btnX' && !btn.closest('#annOverlay')) btn.disabled = b;
  });
  document.getElementById('statusTxt').textContent = msg || '';
}

function applyState(st) {
  currentT = st.time_sec;
  document.getElementById('timeInput').value = fmtClock(currentT);
  document.getElementById('hdrTitle').textContent = st.is_question ? '❓ 帧记 · 记录疑问' : '📝 帧记 · 视频笔记';
  if (st.image_data_url) document.getElementById('thumbImg').src = st.image_data_url;
  refreshThumb();
  document.body.dataset.q = st.is_question ? '1' : '0';
}

function refreshThumb() {
  const img = document.getElementById('thumbImg');
  const hasSrc = !!(img.src && img.src.startsWith('data:image'));
  img.style.display = (hasImage && hasSrc) ? 'block' : 'none';
  document.getElementById('thumbWrap').style.display = (hasImage && hasSrc) ? 'block' : 'none';
  document.getElementById('btnImgToggle').textContent = hasImage ? '去掉图' : '加回图';
}

async function init() {
  if (!sessionId) { document.getElementById('statusTxt').textContent = '缺少会话 ID'; return; }
  try {
    const st = await api('/api/popup/state?id=' + encodeURIComponent(sessionId));
    applyState(st);
    setTimeout(() => document.getElementById('noteText').focus(), 80);
    resizeToContent();
  } catch (e) {
    document.getElementById('statusTxt').textContent = e.message;
  }
}

function resizeToContent() {
  if (!window.vnDesktop) return;
  const body = document.getElementById('mainBody');
  let sum = 24; // padding top + bottom
  for (const child of body.children) {
    if (child.offsetParent !== null || child.id === 'aiBox') {
      if (child.id === 'aiBox' && child.style.display === 'none') continue;
      sum += child.offsetHeight + 9;
    }
  }
  const need = Math.min(860, Math.max(500, sum + 46));
  window.vnDesktop.setPopupHeight(need);
}

function renderAiLite(text) {
  const esc = String(text || '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/^#{1,4}\s*/gm, '');
  return esc.replace(/\*\*(.+?)\*\*/g, '<b style="color:#fff">$1</b>');
}

async function doReseek(t) {
  setBusy(true, '正在定位并重截…');
  try {
    const st = await api('/api/popup/reseek', 'POST', { session_id: sessionId, t });
    applyState(st);
    setBusy(false, '已更新画面');
  } catch (e) {
    setBusy(false, '重截失败');
    alert(e.message);
  }
}

async function doSave(isQuestionOverride) {
  if (savedInfo) return savedInfo;
  const text = document.getElementById('noteText').value.trim();
  const body = { session_id: sessionId, text, use_image: hasImage };
  if (isQuestionOverride !== undefined) body.is_question = isQuestionOverride;
  savedInfo = await api('/api/popup/save', 'POST', body);
  return savedInfo;
}

async function closeWindow(resume = true) {
  if (closed) return;
  closed = true;
  try { await api('/api/popup/close', 'POST', { session_id: sessionId, resume }); } catch (e) {}
  if (window.vnDesktop) window.vnDesktop.closePopupWindow();
  else window.close();
}

async function onSaveClick() {
  if (aiDone) { closeWindow(true); return; }
  setBusy(true, '保存中…');
  try {
    await doSave();
    closeWindow(true);
  } catch (e) {
    setBusy(false, '保存失败');
    alert('保存失败：' + e.message);
  }
}

async function onAskAi() {
  const qText = document.getElementById('noteText').value.trim();
  setBusy(true, '正在记录疑问并请求 AI…');
  try {
    document.body.dataset.q = '1';
    document.getElementById('hdrTitle').textContent = '❓ 帧记 · 记录疑问';
    const sv = await doSave(true);
    const task = await api('/api/ask_ai', 'POST', { note_key: sv.note_key, item_id: sv.item_id });
    const box = document.getElementById('aiBox');
    box.style.display = 'block';
    box.textContent = 'AI 正在结合截图和当时字幕分析，请稍候…';
    resizeToContent();

    const poll = async () => {
      if (closed) return;
      try {
        const t = await api('/api/ai_task?id=' + encodeURIComponent(task.task_id));
        if (closed) return;
        if (t.status === 'running') {
          setBusy(true, 'AI 思考中…');
          setTimeout(poll, 700);
        } else if (t.status === 'done') {
          box.innerHTML = renderAiLite(t.answer || '（空回答）');
          document.getElementById('btnSave').textContent = '看完关闭并继续';
          aiDone = true;
          setBusy(false, '已写入笔记');
          resizeToContent();
        } else {
          box.textContent = 'AI 解答失败：' + (t.error || '');
          setBusy(false, 'AI 请求失败');
        }
      } catch (e) {
        if (!closed) setTimeout(poll, 1200);
      }
    };
    poll();
  } catch (e) {
    setBusy(false, '失败');
    const box = document.getElementById('aiBox');
    box.style.display = 'block';
    box.textContent = 'AI 请求失败：' + e.message;
  }
}

// Toolbar events
document.querySelectorAll('[data-d]').forEach(b => {
  b.onclick = () => doReseek(Math.max(0, currentT + parseFloat(b.dataset.d)));
});
document.getElementById('timeInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); doReseek(Math.max(0, parseClock(e.target.value, currentT))); }
});
document.getElementById('btnImgToggle').onclick = () => { hasImage = !hasImage; refreshThumb(); };
document.getElementById('btnRecap').onclick = () => doReseek(currentT);
document.getElementById('btnSave').onclick = onSaveClick;
document.getElementById('btnAskAi').onclick = onAskAi;
document.getElementById('btnCancel').onclick = () => closeWindow(true);
document.getElementById('btnX').onclick = () => closeWindow(true);
document.getElementById('thumbImg').onclick = () => {
  const src = document.getElementById('thumbImg').src;
  if (src) { document.getElementById('previewImg').src = src; document.getElementById('previewOverlay').style.display = 'flex'; }
};
document.getElementById('previewOverlay').onclick = function () { this.style.display = 'none'; };

const ta = document.getElementById('noteText');
ta.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); onSaveClick(); }
});

window.addEventListener('keydown', (e) => {
  if (document.getElementById('annOverlay').style.display === 'flex') return;
  if (e.key === 'Escape') { e.preventDefault(); closeWindow(true); }
});

// Lightweight annotator
document.getElementById('btnAnnot').onclick = () => {
  const src = document.getElementById('thumbImg').src;
  if (!src) return;
  openAnn(src);
};

function openAnn(dataUrl) {
  const ov = document.getElementById('annOverlay');
  ov.style.display = 'flex';
  const c = document.getElementById('annCanvas');
  const ctx = c.getContext('2d');
  let tool = 'arrow', color = '#ff3b30', history = [], drawing = false, start = null, snap = null;
  const img = new Image();
  img.onload = () => { c.width = img.naturalWidth; c.height = img.naturalHeight; ctx.drawImage(img, 0, 0); pushH(); };
  img.src = dataUrl;

  function pushH() { history.push(ctx.getImageData(0, 0, c.width, c.height)); if (history.length > 25) history.shift(); }
  const btns = ov.querySelectorAll('[data-t]');
  btns.forEach(b => b.onclick = () => { tool = b.dataset.t; btns.forEach(x => x.classList.toggle('primary', x === b)); });
  btns.forEach(x => x.classList.toggle('primary', x.dataset.t === tool));
  ov.querySelectorAll('.dot-color').forEach(d => d.onclick = () => color = d.dataset.c);
  document.getElementById('annUndo').onclick = () => { if (history.length > 1) { history.pop(); ctx.putImageData(history[history.length - 1], 0, 0); } };

  const pt = (e) => { const r = c.getBoundingClientRect(); return { x: (e.clientX - r.left) * c.width / r.width, y: (e.clientY - r.top) * c.height / r.height }; };
  function shape(a, b, t) {
    ctx.strokeStyle = color; ctx.fillStyle = color; ctx.lineWidth = Math.max(4, c.width / 350); ctx.lineCap = 'round';
    if (t === 'pen') { ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke(); }
    else if (t === 'rect') ctx.strokeRect(a.x, a.y, b.x - a.x, b.y - a.y);
    else if (t === 'arrow') {
      const ang = Math.atan2(b.y - a.y, b.x - a.x), hd = Math.hypot(b.x - a.x, b.y - a.y) * 0.2 + 16;
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(b.x, b.y);
      ctx.lineTo(b.x - hd * Math.cos(ang - 0.45), b.y - hd * Math.sin(ang - 0.45));
      ctx.lineTo(b.x - hd * Math.cos(ang + 0.45), b.y - hd * Math.sin(ang + 0.45));
      ctx.closePath(); ctx.fill();
    }
  }
  c.onpointerdown = (e) => {
    const p = pt(e);
    if (tool === 'text') {
      const txt = prompt('输入标注文字：');
      if (txt) { ctx.font = `bold ${Math.round(c.width / 30)}px sans-serif`; ctx.lineWidth = 6; ctx.strokeStyle = '#000'; ctx.strokeText(txt, p.x, p.y); ctx.fillStyle = color; ctx.fillText(txt, p.x, p.y); pushH(); }
      return;
    }
    drawing = true; start = p; snap = ctx.getImageData(0, 0, c.width, c.height);
    c.setPointerCapture(e.pointerId);
  };
  c.onpointermove = (e) => { if (!drawing) return; const p = pt(e); if (tool === 'pen') { shape(start, p, 'pen'); start = p; } else { ctx.putImageData(snap, 0, 0); shape(start, p, tool); } };
  c.onpointerup = () => { if (drawing) { drawing = false; pushH(); } };

  const cleanup = () => {
    ov.style.display = 'none';
    document.removeEventListener('keydown', keyH, true);
  };
  document.getElementById('annCancel').onclick = cleanup;
  document.getElementById('annOk').onclick = async () => {
    const out = c.toDataURL('image/jpeg', 0.92);
    try {
      const st = await api('/api/popup/update_image', 'POST', { session_id: sessionId, image_base64: out });
      applyState(st);
      savedInfo = null; // image changed; allow saving updated snapshot? Keep saved if already saved earlier
    } catch (e) { alert('更新标注图失败：' + e.message); }
    cleanup();
  };
  function keyH(e) {
    if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); cleanup(); }
  }
  document.addEventListener('keydown', keyH, true);
}

init();
