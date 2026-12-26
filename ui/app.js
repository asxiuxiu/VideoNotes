const state = { config: null, meta: null, health: null, hkDraft: {}, obStepIdx: 0, obDraft: {} };
let obPollTimer = null;
let searchTimer = null;
let listeningHkAction = null;
let currentTab = 'home';

const TAB_META = {
  home: ['首页 · 快速上手', '看视频时按下快捷键，截图、时间点和心得会自动写进你的 Markdown 笔记'],
  notes: ['笔记速查', '按包浏览或搜索你的所有视频笔记，点蓝色时间点直接跳回视频对应秒数'],
  ai: ['AI 答疑中心', '把没看懂的快捷键和操作攒在这里，让 AI 看图结合字幕批量解答'],
  shortcuts: ['快捷键与联动', '自定义全局快捷键，或在这里现场测试本地播放器截图联动'],
  settings: ['设置', '目录、归包、AI 模型和通用偏好设置（新手不需要动这里也能正常用）'],
};

const HK_INFO = [
  { action: 'screenshot', icon: '📸', title: '静默秒截', scene: '看到好画面按一下，不弹窗也不暂停，原图和时间点直接存进笔记。', tag: '适合快速囤参考图' },
  { action: 'note', icon: '📝', title: '浮框记笔记', scene: '自动暂停并弹出置顶小窗，带着当前截图，写完回车自动接着看。', tag: '支持 -2s 微调重截和圈画' },
  { action: 'question', icon: '❓', title: '浮框记疑问', scene: '没看懂老师按了什么键？一键记为疑问，可当场问 AI，也能攒着以后批量解答。', tag: '自动带 #疑问 标签' },
  { action: 'panel', icon: '📖', title: '本集笔记速查', scene: '随时调出当前视频已经记过的笔记，点一下时间点就跳回原位置。', tag: '复习时特别好用' },
];

async function api(path, method = 'GET', body = null) {
  const opts = { method, headers: { 'Content-Type': 'application/json' } };
  if (body !== null) opts.body = JSON.stringify(body);
  const r = await fetch(path, opts);
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status));
  return d;
}

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function renderMdLite(s) {
  return escapeHtml(s).replace(/^#{1,4}\s*/gm, '').replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
}

function toast(msg, ms = 2800) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.style.display = 'block';
  clearTimeout(t._t);
  t._t = setTimeout(() => { t.style.display = 'none'; }, ms);
}

function copyTextSmart(text) {
  if (window.vnDesktop) return window.vnDesktop.copyText(text);
  if (navigator.clipboard) return navigator.clipboard.writeText(text);
  return Promise.resolve();
}

function openExternalSmart(url) {
  if (!url) return;
  if (url.startsWith('potnote://')) {
    const qs = url.split('?')[1] || '';
    fetch('/jump?' + qs).catch(() => {});
    toast('已让本地播放器跳回该时间点播放');
    return;
  }
  if (/\/jump\?/.test(url)) {
    fetch(url).catch(() => {});
    toast('已让本地播放器跳回该时间点播放');
    return;
  }
  if (window.vnDesktop) window.vnDesktop.openExternal(url);
  else window.open(url, '_blank');
}

function getPlatform() {
  if (window.vnDesktop && window.vnDesktop.platform) return window.vnDesktop.platform;
  return (state.meta && state.meta.platform) || (state.health && state.health.platform) || '';
}

function isMacPlatform() { return getPlatform() === 'darwin'; }

function specToKeycaps(spec) {
  if (!spec) return '<kbd>未设置</kbd>';
  const mac = isMacPlatform();
  return String(spec).split('+').map(p => {
    const m = { ctrl: 'Ctrl', control: 'Ctrl', alt: mac ? 'Option' : 'Alt', shift: 'Shift', win: mac ? 'Cmd' : 'Win', super: mac ? 'Cmd' : 'Super', cmd: 'Cmd', meta: 'Cmd', space: 'Space' };
    const label = m[p.trim().toLowerCase()] || (p.trim().length === 1 ? p.trim().toUpperCase() : p.trim());
    return `<kbd>${escapeHtml(label)}</kbd>`;
  }).join('');
}

function switchTab(tab) {
  currentTab = tab;
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.getElementById('page-' + tab)?.classList.add('active');
  document.querySelectorAll('.nav-item[data-nav]').forEach(n => n.classList.toggle('active', n.dataset.nav === tab));
  const [title, sub] = TAB_META[tab] || TAB_META.home;
  document.getElementById('pageTitle').textContent = title;
  document.getElementById('pageSub').textContent = sub;
  if (tab === 'home') refreshHome();
  if (tab === 'notes') loadNotes();
  if (tab === 'ai') loadAiInbox();
  if (tab === 'shortcuts') renderShortcutsPage();
  if (tab === 'settings') fillSettings();
}

document.querySelectorAll('.nav-item[data-nav]').forEach(n => {
  n.addEventListener('click', () => switchTab(n.dataset.nav));
});

// ---------------- Data Loading ----------------

async function loadBase() {
  const [cfgRes, health] = await Promise.all([api('/api/config'), api('/api/health')]);
  state.config = cfgRes.config;
  state.meta = cfgRes.meta;
  state.health = health;
  state.hkDraft = Object.assign({}, cfgRes.config.hotkeys || {});
  const extOk = health.ext_connected;
  document.getElementById('sideServiceStatus').innerHTML = `<span style="color:var(--green)">●</span> 本地服务正常${extOk ? ' · 网页插件已连' : ''}`;
  document.getElementById('webPreviewBanner').style.display = window.vnDesktop ? 'none' : 'block';
}

async function refreshHealthOnly() {
  try {
    state.health = await api('/api/health');
  } catch (e) {}
}

// ---------------- HOME ----------------

async function refreshHome() {
  await refreshHealthOnly();
  const h = state.health || {};
  const c = state.config || {};

  const playerBackend = h.player_backend || '本地播放器';
  const cards = [
    {
      label: '本地服务', ok: !!h.ok, dotColor: h.ok ? 'var(--green)' : 'var(--red)',
      status: h.ok ? '运行正常' : '异常',
      desc: `端口 ${h.port || '-'} · 数据只存本机`, linkText: '', link: null,
    },
    {
      label: '网页插件（看网页视频用）', ok: !!h.ext_connected, dotColor: h.ext_connected ? 'var(--green)' : '#7d8bad',
      status: h.ext_connected ? '已连接' : '未连接（按需安装）',
      desc: h.ext_connected ? 'B站 / YouTube 等网页快捷键已就绪' : '只看本地视频可忽略；看网页视频需装插件',
      linkText: h.ext_connected ? '' : '安装或查看插件引导 →',
      link: () => openOnboarding(3),
    },
    {
      label: `本地播放器（${playerBackend}）`, ok: !!h.potplayer_running, dotColor: h.potplayer_running ? 'var(--green)' : (h.player_path ? '#7d8bad' : 'var(--amber)'),
      status: h.potplayer_running ? '正在播放/就绪' : (h.player_path ? '已检测到程序（当前未联动）' : '未检测到程序'),
      desc: h.potplayer_running ? '现在按截图快捷键就能抓取画面' : (h.player_path || '可设置程序路径，或改用 MPV'),
      linkText: h.potplayer_running ? '' : '本地播放器联动说明 →',
      link: () => openOnboarding(2),
    },
    {
      label: 'AI 答疑模型', ok: !!h.ai_configured, dotColor: h.ai_configured ? 'var(--green)' : 'var(--amber)',
      status: h.ai_configured ? '已就绪' : '未配置 API（可选）',
      desc: h.ai_configured ? (h.ai_model || '') : '可填自己的模型 Key，或用本地 AI 助手免费解答',
      linkText: h.ai_configured ? '' : '去配置 AI →',
      link: () => switchTab('settings'),
    },
  ];
  document.getElementById('homeStatusGrid').innerHTML = cards.map((x, i) => `
    <div class="status-card">
      <div class="status-top"><span class="dot" style="background:${x.dotColor}"></span>${escapeHtml(x.label)}</div>
      <div class="status-desc" style="color:#e6edff;font-weight:600;margin-top:6px">${escapeHtml(x.status)}</div>
      <div class="status-desc" title="${escapeHtml(x.desc)}">${escapeHtml(x.desc)}</div>
      ${x.link ? `<button class="status-link" onclick="homeStatusActions[${i}]()">${escapeHtml(x.linkText)}</button>` : ''}
    </div>
  `).join('');
  window.homeStatusActions = cards.map(x => x.link || (() => {}));
  const descEl = document.getElementById('demoShotDesc');
  if (descEl) descEl.textContent = `只要你的 ${playerBackend} 正在播放视频，点右侧按钮，我们会现场抓一张干净原画存进笔记给你看。`;

  document.getElementById('homeHotkeyCards').innerHTML = HK_INFO.map(info => {
    const spec = (c.hotkeys || {})[info.action] || '';
    return `
      <div class="hk-card">
        <div class="h-title">${info.icon} ${info.title}</div>
        <div class="keycaps">${specToKeycaps(spec)}</div>
        <div class="hk-desc">${info.scene}</div>
        <div class="tag-pill">${info.tag}</div>
        <div class="hk-foot">
          <button class="link-btn" onclick="switchTab('shortcuts')">自定义按键</button>
          <span style="color:var(--muted2)">全局生效</span>
        </div>
      </div>`;
  }).join('');

  await renderRecentNotes();
}

async function renderRecentNotes() {
  const box = document.getElementById('homeRecentNotes');
  try {
    const r = await api('/api/notes_list?limit=5');
    if (!r.items.length) {
      const noteKeys = specToKeycaps((state.config?.hotkeys || {}).note || 'ctrl+alt+n');
      box.innerHTML = `<div class="empty">还没有笔记。<br>打开一个网页视频（装好插件后）或本地视频，按 ${noteKeys} 记下第一条吧！<br><span style="font-size:12px">小贴士：本地播放器正在播放时，点上方「立即抓一张试试」也能马上看到效果。</span></div>`;
      return;
    }
    box.innerHTML = r.items.map(renderNoteCardHtml).join('');
  } catch (e) {
    box.innerHTML = `<div class="empty">加载失败：${escapeHtml(e.message)}</div>`;
  }
}

function renderNoteCardHtml(it, showAiActions = false) {
  const thumb = it.image_url
    ? `<img class="note-thumb" src="${escapeHtml(it.image_url)}" onclick="openLightbox('${escapeHtml(it.image_url)}')" alt="">`
    : `<div class="note-thumb-placeholder">纯文字笔记</div>`;
  const aiBlock = it.ai_answer ? `<div class="ai-ans">${renderMdLite(it.ai_answer)}</div>` : '';
  const statusBadges = it.is_question
    ? `<span class="q-badge">❓ 疑问</span>` + (it.ai_answer ? `<span class="st-ok">AI 已解答</span>` : `<span class="st-wait">待解答</span>`)
    : '';
  const aiBtn = showAiActions && it.is_question
    ? `<button class="btn ${it.ai_answer ? 'secondary' : 'purple'} sm" onclick="askSingleAi('${it.note_key}','${it.item_id}', this)">${it.ai_answer ? '重新问 AI' : '✦ 让 AI 解答这条'}</button>`
    : '';
  return `
    <div class="note-item" data-iid="${escapeHtml(it.item_id)}">
      ${thumb}
      <div class="note-body">
        <div class="note-meta">
          <button class="ts-btn" data-jump="${escapeHtml(it.jump_link)}" title="点击跳回视频对应时间">▶ ${escapeHtml(it.time_label)}</button>
          <span class="pack-tag" title="所在归包">${escapeHtml(it.pack || '')}</span>
          ${it.title !== it.pack ? `<span class="pack-tag" style="background:transparent;color:#7d8bad">${escapeHtml(it.title)}</span>` : ''}
          ${statusBadges}
          <span style="margin-left:auto">${aiBtn} <button class="btn danger-ghost sm" onclick="deleteOneNote('${it.note_key}','${it.item_id}',this)" title="删除这条笔记">删</button></span>
        </div>
        ${it.text ? `<div class="note-text">${escapeHtml(it.text)}</div>` : ''}
        ${aiBlock}
      </div>
    </div>`;
}

// Global click delegation for jump buttons (handles dynamically rendered links)
document.addEventListener('click', (e) => {
  const btn = e.target.closest('.ts-btn[data-jump]');
  if (btn) { openExternalSmart(btn.dataset.jump); }
});

document.getElementById('btnLiveDemoShot').addEventListener('click', async (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  btn.textContent = '正在抓取播放器画面…';
  try {
    await api('/api/local_capture', 'POST', { mode: 'screenshot' });
    await new Promise(r => setTimeout(r, 400));
    const r = await api('/api/notes_list?limit=1');
    const it = r.items[0];
    if (it) {
      document.getElementById('demoShotResult').style.display = 'block';
      document.getElementById('demoShotImg').src = it.image_url || '';
      document.getElementById('demoShotTime').textContent = '时间点 ' + it.time_label;
      document.getElementById('demoShotPath').textContent = '所属笔记：' + it.title;
      renderRecentNotes();
    }
    toast('截图成功！已经写进你的 Markdown 笔记了');
  } catch (err) {
    toast('测试未成功：' + err.message, 5000);
  } finally {
    btn.disabled = false;
    btn.textContent = '▶ 立即抓一张试试';
  }
});

function openLightbox(src) {
  document.getElementById('lightboxImg').src = src;
  document.getElementById('lightbox').style.display = 'flex';
}

async function deleteOneNote(nk, iid, btn) {
  if (!confirm('确定删除这一条笔记块吗？只会删掉这一条和它的截图，不影响文件里其他笔记。')) return;
  try {
    await api('/api/delete_item', 'POST', { note_key: nk, item_id: iid });
    btn.closest('.note-item')?.remove();
    toast('已删除这条笔记');
  } catch (e) { toast('删除失败：' + e.message); }
}

// ---------------- NOTES PAGE ----------------

function debounceLoadNotes() {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(loadNotes, 260);
}

async function loadNotes() {
  const q = encodeURIComponent(document.getElementById('notesQuery').value.trim());
  const pack = encodeURIComponent(document.getElementById('notesPack').value || '');
  const oq = document.getElementById('notesOnlyQ').checked;
  const r = await api(`/api/notes_list?q=${q}&pack=${pack}&only_questions=${oq}&limit=300`);
  const sel = document.getElementById('notesPack');
  const cur = sel.value;
  sel.innerHTML = '<option value="">全部归包（共 ' + (r.packs || []).length + ' 个包）</option>' + (r.packs || []).map(p => `<option value="${escapeHtml(p)}">${escapeHtml(p)}</option>`).join('');
  sel.value = cur;
  document.getElementById('notesList').innerHTML = r.items.length
    ? r.items.map(renderNoteCardHtml).join('')
    : '<div class="empty">没有符合条件的笔记。换个关键词或清除筛选试试。</div>';
}

async function organizeFromNotesPage() {
  try {
    const r = await api('/api/organize', 'POST', {});
    toast(`整理完成：新归包 ${r.report.moved} 篇（已自动备份旧结构）`);
    loadNotes();
  } catch (e) { toast('整理失败：' + e.message); }
}

// ---------------- AI INBOX ----------------

async function loadAiInbox() {
  const r = await api('/api/notes_list?only_questions=true&limit=400');
  const items = r.items || [];
  const pending = items.filter(x => !x.ai_answer).length;
  document.getElementById('aiCountTotal').textContent = items.length;
  document.getElementById('aiCountPending').textContent = pending;
  document.getElementById('aiCountDone').textContent = items.length - pending;
  const badge = document.getElementById('navAiBadge');
  if (pending > 0) { badge.style.display = 'inline-block'; badge.textContent = pending; }
  else badge.style.display = 'none';

  document.getElementById('aiQuestionsList').innerHTML = items.length
    ? items.map(it => renderNoteCardHtml(it, true)).join('')
    : `<div class="empty">🎉 目前没有标记为 #疑问 的笔记。<br>看视频遇到不懂的操作时，按 ${specToKeycaps((state.config?.hotkeys || {}).question || 'ctrl+alt+q')} 记下来，它们就会出现在这里。</div>`;
}

async function askSingleAi(nk, iid, btn) {
  btn.disabled = true;
  btn.textContent = 'AI 思考中…';
  try {
    const r = await api('/api/ask_ai', 'POST', { note_key: nk, item_id: iid });
    const tid = r.task_id;
    const poll = async () => {
      try {
        const t = await api('/api/ai_task?id=' + tid);
        if (t.status === 'running') { setTimeout(poll, 1000); return; }
        if (t.status === 'done') {
          toast('AI 解答已写入笔记');
          loadAiInbox();
        } else {
          btn.disabled = false; btn.textContent = '重试';
          toast('AI 解答失败：' + (t.error || ''), 5000);
        }
      } catch (e) { setTimeout(poll, 2000); }
    };
    poll();
  } catch (e) {
    btn.disabled = false; btn.textContent = '重试';
    toast('启动失败：' + e.message, 4500);
  }
}

document.getElementById('btnBatchAi').addEventListener('click', async () => {
  const btn = document.getElementById('btnBatchAi');
  const bar = document.getElementById('batchProgress');
  const txt = document.getElementById('batchAiText');
  btn.disabled = true;
  try {
    if (!state.health?.ai_configured) {
      await refreshHealthOnly();
      if (!state.health?.ai_configured) {
        btn.disabled = false;
        txt.textContent = '尚未配置看图模型 API。请点右侧「模型 API 设置」填写，或使用旁边的「复制提示词给本地 AI 助手」免费解答。';
        txt.style.color = 'var(--amber)';
        return;
      }
    }
    txt.style.color = '';
    const r = await api('/api/ask_ai', 'POST', { batch: 'all' });
    if (!r.total) {
      txt.textContent = '当前没有待解答的疑问（都已解答过啦）。';
      btn.disabled = false;
      return;
    }
    bar.style.display = 'block';
    const timer = setInterval(async () => {
      try {
        const t = await api('/api/ai_task?id=' + r.task_id);
        bar.firstElementChild.style.width = (t.total ? (t.done / t.total * 100) : 0) + '%';
        txt.textContent = `AI 正在逐条看截图和字幕解答：已完成 ${t.done}/${t.total}（成功 ${t.ok_count || 0} 条）…`;
        if (t.status !== 'running') {
          clearInterval(timer);
          bar.style.display = 'none';
          btn.disabled = false;
          txt.textContent = `批量解答结束：成功 ${t.ok_count}/${t.total} 条。` + (t.error ? '\n部分失败原因：' + t.error : '');
          loadAiInbox();
        }
      } catch (e) { clearInterval(timer); btn.disabled = false; }
    }, 1100);
  } catch (e) {
    btn.disabled = false;
    toast('启动失败：' + e.message + '（可在「设置」里检查 AI Key）', 4500);
  }
});

function copyKimiPrompt() {
  const nd = (state.config && state.config.notes_dir) || '（笔记目录）';
  const profile = (state.config?.ai?.user_profile || '').trim();
  const profileLine = profile
    ? `我的背景：${profile}`
    : '请用通俗易懂的中文大白话解答，不默认我懂专业术语，遇到术语先一句话解释它是什么';
  const prompt = `请帮我解答视频笔记里的疑问。笔记目录在：${nd}\n` +
    `请找出该目录下所有带 #疑问 的 Markdown 笔记中尚未解答的条目（已有 AI 解答标注块 <!-- vn-ai-start --> 的跳过），` +
    `结合每条疑问里的截图（attachments 相对路径图片，请用工具读取图片查看画面）和 <!-- vn-sub: ... --> 字幕上下文，以及我写的疑问内容来回答。\n` +
    `要求：${profileLine}；如果是快捷键或软件操作问题，优先从字幕里找老师提到的按键，并结合截图界面与光标位置判断；明确区分【确定】和【推测】，并告诉我怎么在软件里验证。\n` +
    `写回格式：把每条答案放到对应疑问块内的 <!-- vn-ai-start --> 与 <!-- vn-ai-end --> 两行注释之间（没有这两行就插在该条图片下方），用 "> AI 解答：" 加 "> 答案内容" 的引用格式，绝不修改我写的其他文字。`;
  copyTextSmart(prompt).then(() => toast('提示词已复制！粘贴给 Kimi Code / Claude Code 等能读写本地文件的 AI 助手即可', 5500));
}

// ---------------- SHORTCUTS PAGE ----------------

async function renderShortcutsPage() {
  state.hkDraft = Object.assign({}, state.config.hotkeys || {});
  renderHkRows();
  renderPlayerCheatSheet();
  await refreshHkStatusBadges();
}

function renderPlayerCheatSheet() {
  const wrap = document.getElementById('playerCheatWrap');
  if (!wrap) return;
  const isWin = getPlatform() === 'win32';
  const lp = (state.config && state.config.local_player) || 'auto';
  const usePot = isWin && (lp === 'potplayer' || (lp === 'auto' && state.health?.player_backend !== 'MPV'));
  if (usePot) {
    wrap.innerHTML = `
      <div class="card">
        <h3>PotPlayer 实用快捷键（配合抠细节效率翻倍）</h3>
        <div class="card-sub">以下是 PotPlayer 常见默认按键，如改过自定义按键以你的播放器设置为准：</div>
        <div class="feat-grid">
          <div class="feat-card"><div class="keycaps"><kbd>D</kbd> <kbd>F</kbd></div><div><div class="feat-t">上一帧 / 下一帧</div><div class="feat-d">精确逐帧步进，看清动作姿态变化</div></div></div>
          <div class="feat-card"><div class="keycaps"><kbd>G</kbd></div><div><div class="feat-t">按时间或帧号跳转</div><div class="feat-d">弹出小框直接输入秒数或帧号定位</div></div></div>
          <div class="feat-card"><div class="keycaps"><kbd>Space</kbd></div><div><div class="feat-t">播放 / 暂停</div><div class="feat-d">暂停后画面最稳，帧记也会帮你自动暂停</div></div></div>
          <div class="feat-card"><div class="keycaps"><kbd>X</kbd> <kbd>C</kbd></div><div><div class="feat-t">减速 / 加速</div><div class="feat-d">慢速看细节，按 Z 恢复默认速度</div></div></div>
        </div>
      </div>`;
  } else {
    wrap.innerHTML = `
      <div class="card">
        <h3>MPV 实用快捷键（MPV 默认键位）</h3>
        <div class="card-sub">MPV 界面极简，熟悉这几个键看细节最顺手（若改过 input.conf 以你的配置为准）：</div>
        <div class="feat-grid">
          <div class="feat-card"><div class="keycaps"><kbd>.</kbd> <kbd>,</kbd></div><div><div class="feat-t">下一帧 / 上一帧</div><div class="feat-d">精确逐帧步进，暂停状态下特别好用</div></div></div>
          <div class="feat-card"><div class="keycaps"><kbd>[</kbd> <kbd>]</kbd></div><div><div class="feat-t">减速 / 加速播放</div><div class="feat-d">按 Backspace 一键恢复 1.0 倍速</div></div></div>
          <div class="feat-card"><div class="keycaps"><kbd>Space</kbd></div><div><div class="feat-t">播放 / 暂停</div><div class="feat-d">暂停后画面最稳，帧记也会帮你自动暂停</div></div></div>
          <div class="feat-card"><div class="keycaps"><kbd>&#96;</kbd></div><div><div class="feat-t">打开控制台输入跳转</div><div class="feat-d">输入 seek 秒数 回车即可精确跳转</div></div></div>
        </div>
      </div>`;
  }
}

function renderHkRows() {
  const rowsHtml = HK_INFO.map(info => `
    <div class="hk-row" data-act="${info.action}">
      <div style="flex:1">
        <div style="font-weight:600">${info.icon} ${info.title}</div>
        <div class="f-help">${info.scene}</div>
      </div>
      <div class="hk-rec" data-act="${info.action}">${escapeHtml(state.hkDraft[info.action] || '未设置（点击设置）')}</div>
      <button class="btn danger-ghost sm" onclick="clearHkAction('${info.action}')">清除</button>
      <div class="hk-st" style="min-width:180px;font-size:12px"></div>
    </div>
  `).join('');
  document.getElementById('hkSettingsRows').innerHTML = rowsHtml;

  document.querySelectorAll('.hk-rec').forEach(box => {
    box.onclick = () => {
      document.querySelectorAll('.hk-rec').forEach(b => b.classList.remove('listening'));
      box.classList.add('listening');
      listeningHkAction = box.dataset.act;
      box.textContent = '请按下组合键…';
    };
  });
}

document.addEventListener('keydown', (e) => {
  if (!listeningHkAction) return;
  e.preventDefault(); e.stopPropagation();
  if (['Control', 'Alt', 'Shift', 'Meta'].includes(e.key)) return;
  const parts = [];
  if (e.ctrlKey) parts.push('ctrl');
  if (e.altKey) parts.push('alt');
  if (e.shiftKey) parts.push('shift');
  if (e.metaKey) parts.push(isMacPlatform() ? 'cmd' : 'win');
  let k = e.key.toLowerCase();
  if (k === ' ') k = 'space';
  if (k === 'escape') k = 'esc';
  parts.push(k);
  state.hkDraft[listeningHkAction] = parts.join('+');
  document.querySelector(`.hk-rec[data-act="${listeningHkAction}"]`).textContent = parts.join('+');
  document.querySelector(`.hk-rec[data-act="${listeningHkAction}"]`).classList.remove('listening');
  listeningHkAction = null;
}, true);

function clearHkAction(act) {
  state.hkDraft[act] = '';
  const box = document.querySelector(`.hk-rec[data-act="${act}"]`);
  if (box) box.textContent = '未设置';
}

function resetDefaultHk() {
  state.hkDraft = { screenshot: 'ctrl+alt+s', note: 'ctrl+alt+n', question: 'ctrl+alt+q', panel: 'ctrl+alt+j' };
  renderHkRows();
}

async function refreshHkStatusBadges(statusMap) {
  let st = statusMap || {};
  if (!statusMap) {
    if (window.vnDesktop) st = await window.vnDesktop.getHotkeyStatus();
    else { const h = await api('/api/health'); st = h.hotkeys || {}; }
  }
  document.querySelectorAll('#hkSettingsRows .hk-row').forEach(row => {
    const s = st[row.dataset.act];
    const el = row.querySelector('.hk-st');
    if (!s) { el.innerHTML = ''; return; }
    el.innerHTML = s.ok
      ? '<span style="color:var(--green)">✓ 全局快捷键已生效</span>'
      : `<span style="color:var(--red)">⚠ ${escapeHtml(s.error || '注册失败（可能被占用）')}</span>`;
  });
}


async function testLocalPopup(mode) {
  if (!window.vnDesktop) { toast('请在桌面 App 里预览本地悬浮小窗'); return; }
  const r = await window.vnDesktop.testOpenPopup(mode);
  if (!r.ok) toast('打开浮框未成功：' + (r.error || '') + '（请先用 PotPlayer/MPV 播放一个本地视频）', 5000);
  else toast('悬浮小窗已弹出（一直置顶显示）');
}

async function saveShortcuts() {
  try {
    await api('/api/config', 'POST', { hotkeys: state.hkDraft });
    state.config.hotkeys = Object.assign({}, state.hkDraft);
    let st = null;
    if (window.vnDesktop) st = await window.vnDesktop.reloadHotkeys();
    await refreshHkStatusBadges(st);
    toast('快捷键已保存并生效');
  } catch (e) { toast('保存失败：' + e.message); }
}

// ---------------- SETTINGS PAGE ----------------

function fillSettings() {
  const c = state.config || {};
  const ai = c.ai || {};
  document.getElementById('set_notes_dir').value = c.notes_dir || '';
  document.getElementById('set_video_root').value = c.video_root || '';
  document.getElementById('set_local_player').value = c.local_player || 'auto';
  document.getElementById('set_potplayer_path').value = c.potplayer_path || '';
  document.getElementById('set_mpv_path').value = c.mpv_path || '';
  document.getElementById('set_web_single_mode').value = c.web_single_pack_mode || 'up';
  document.getElementById('set_ai_base').value = ai.base_url || '';
  document.getElementById('set_ai_key').value = ai.api_key || '';
  document.getElementById('set_ai_model').value = ai.model || '';
  document.getElementById('set_ai_timeout').value = ai.timeout || 90;
  document.getElementById('set_ai_prompt').value = ai.prompt_template || '';
  document.getElementById('set_ai_user_profile').value = ai.user_profile || '';
  document.getElementById('set_topic_cats').value = (c.topic_categories || []).join(', ');
  document.getElementById('set_ai_extra_headers').value = ai.extra_headers ? JSON.stringify(ai.extra_headers) : '';
  document.getElementById('set_autostart').checked = !!(state.meta && state.meta.autostart);
  if (window.vnDesktop && window.vnDesktop.getAutostart) {
    window.vnDesktop.getAutostart().then(v => { document.getElementById('set_autostart').checked = !!v; });
  }
  document.getElementById('set_pause').checked = c.pause_on_popup !== false;
  document.getElementById('set_resume').checked = c.resume_after_popup !== false;
  document.getElementById('aiCurModelLabel').textContent = (ai.model || '未设置') + (ai.api_key ? '（已填 Key）' : '（未填 Key）');
  updatePlayerSettingsVisibility();
}

function updatePlayerSettingsVisibility() {
  const lp = document.getElementById('set_local_player').value || 'auto';
  const isWin = getPlatform() === 'win32';
  document.getElementById('potplayerPathWrap').style.display = (isWin && lp !== 'mpv') ? 'block' : 'none';
  document.getElementById('mpvPathWrap').style.display = (lp !== 'potplayer') ? 'block' : 'none';
  const info = document.getElementById('playerDetectInfo');
  const pot = state.meta?.potplayer_detected || '未检测到';
  const mpv = state.meta?.mpv_detected || '未检测到';
  info.innerHTML = `自动检测结果 — PotPlayer：${escapeHtml(pot)}；MPV：${escapeHtml(mpv)}。当前生效后端：<b>${escapeHtml(state.health?.player_backend || '-')}</b>`;
}

function onPlayerSelectChange() { updatePlayerSettingsVisibility(); }

async function browseDir(inputId) {
  if (window.vnDesktop) {
    const cur = document.getElementById(inputId).value.trim();
    const p = await window.vnDesktop.chooseDirectory(cur || undefined);
    if (p) document.getElementById(inputId).value = p;
  } else {
    document.getElementById(inputId).focus();
    toast('当前是网页预览模式，请直接粘贴文件夹路径（在桌面 App 里可弹窗选择）');
  }
}

async function browseFileInto(inputId) {
  if (window.vnDesktop && window.vnDesktop.chooseFile) {
    const cur = document.getElementById(inputId).value.trim();
    const p = await window.vnDesktop.chooseFile(cur || undefined);
    if (p) document.getElementById(inputId).value = p;
  } else {
    document.getElementById(inputId).focus();
    toast('请手动输入或粘贴程序路径');
  }
}

async function saveBasicSettings() {
  try {
    const r = await api('/api/config', 'POST', {
      notes_dir: document.getElementById('set_notes_dir').value.trim(),
      video_root: document.getElementById('set_video_root').value.trim(),
    });
    state.config = r.config;
    toast('已保存笔记存放位置');
  } catch (e) { toast('保存失败：' + e.message); }
}

async function savePlayerSettings() {
  try {
    const r = await api('/api/config', 'POST', {
      local_player: document.getElementById('set_local_player').value,
      potplayer_path: document.getElementById('set_potplayer_path').value.trim(),
      mpv_path: document.getElementById('set_mpv_path').value.trim(),
      web_single_pack_mode: document.getElementById('set_web_single_mode').value,
    });
    state.config = r.config;
    await loadBase();
    updatePlayerSettingsVisibility();
    toast('已保存播放器与归包设置');
  } catch (e) { toast('保存失败：' + e.message); }
}

async function launchMpvWithIpc() {
  const msg = document.getElementById('mpvHelperMsg');
  msg.textContent = '正在以联动模式启动 MPV…';
  try {
    const mpvPathEl = document.getElementById('set_mpv_path');
    if (mpvPathEl && mpvPathEl.value.trim()) {
      await api('/api/config', 'POST', { mpv_path: mpvPathEl.value.trim() });
      state.config.mpv_path = mpvPathEl.value.trim();
    }
    await api('/api/player/launch_mpv_ipc', 'POST', {});
    msg.textContent = '✓ MPV 已启动并开启联动接口，可以直接播放视频并按帧记快捷键。';
    await refreshHealthOnly();
  } catch (e) {
    msg.textContent = '启动失败：' + e.message + '（可在上方指定 MPV 程序路径）';
  }
}

async function enableMpvConfIpc() {
  if (!confirm('这会在你的 MPV 配置文件 mpv.conf 中追加一行 input-ipc-server 配置（不会删除原有配置），以后双击普通图标打开 MPV 也能被帧记控制。\n\n确定继续吗？')) return;
  const msg = document.getElementById('mpvHelperMsg');
  try {
    const r = await api('/api/player/enable_mpv_ipc_conf', 'POST', {});
    msg.textContent = `✓ 已写入 ${r.config_file}。请把已打开的 MPV 窗口完全关闭后重新打开，即可生效。`;
  } catch (e) {
    msg.textContent = '写入失败：' + e.message;
  }
}

async function organizeFromSettings() {
  const msg = document.getElementById('organizeMsg');
  msg.textContent = '正在备份并整理…';
  try {
    const r = await api('/api/organize', 'POST', {});
    const rep = r.report;
    msg.textContent = `整理完成：新归包 ${rep.moved} 篇，已归位 ${rep.skipped} 篇。` +
      (rep.backup_dir ? `\n旧结构已备份到：${rep.backup_dir}` : '') +
      (rep.warnings.length ? `\n提示：${rep.warnings.join('；')}` : '');
    toast('归包完成');
  } catch (e) { msg.textContent = '整理失败：' + e.message; }
}

function applyPreset(name) {
  const presets = {
    moonshot: { base: 'https://api.moonshot.cn/v1', model: 'kimi-latest' },
    dashscope: { base: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-vl-plus' },
    zhipu: { base: 'https://open.bigmodel.cn/api/paas/v4', model: 'glm-4v-flash' },
    openai: { base: 'https://api.openai.com/v1', model: 'gpt-4o-mini' },
    siliconflow: { base: 'https://api.siliconflow.cn/v1', model: 'Qwen/Qwen2.5-VL-72B-Instruct' },
  };
  const p = presets[name];
  if (p) {
    document.getElementById('set_ai_base').value = p.base;
    document.getElementById('set_ai_model').value = p.model;
  }
}

function toggleKeyVis(id) {
  const el = document.getElementById(id);
  el.type = el.type === 'password' ? 'text' : 'password';
}

async function saveAiSettings(andTest) {
  const out = document.getElementById('aiSetResult');
  let extra = state.config.ai.extra_headers || {};
  const rawExtra = document.getElementById('set_ai_extra_headers').value.trim();
  try {
    extra = rawExtra ? JSON.parse(rawExtra) : {};
  } catch (e) { out.textContent = '额外请求头 JSON 格式有误'; out.style.color = 'var(--red)'; return; }

  const ai = {
    base_url: document.getElementById('set_ai_base').value.trim(),
    api_key: document.getElementById('set_ai_key').value.trim(),
    model: document.getElementById('set_ai_model').value.trim(),
    timeout: parseInt(document.getElementById('set_ai_timeout').value || '90', 10),
    prompt_template: document.getElementById('set_ai_prompt').value || undefined,
    user_profile: document.getElementById('set_ai_user_profile').value.trim(),
    extra_headers: extra,
  };
  if (!ai.prompt_template) delete ai.prompt_template;
  const cats = document.getElementById('set_topic_cats').value.split(/[,，]/).map(s => s.trim()).filter(Boolean);
  try {
    await api('/api/config', 'POST', { ai, topic_categories: cats.length ? cats : (state.config.topic_categories || undefined) });
    await loadBase();
    document.getElementById('aiCurModelLabel').textContent = ai.model + '（已保存）';
    if (!andTest) { out.textContent = '✓ AI 配置已保存'; out.style.color = 'var(--green)'; toast('AI 配置已保存'); return; }
    out.textContent = '正在发送测试图片…';
    out.style.color = 'var(--muted)';
    const t = await api('/api/test_ai', 'POST', { ai });
    out.textContent = `✓ 连接与看图测试通过！模型 ${t.model || ai.model} 回答：“${t.reply}”`;
    out.style.color = 'var(--green)';
  } catch (e) {
    out.textContent = '测试未通过：' + e.message;
    out.style.color = 'var(--red)';
  }
}

async function saveGeneralToggles() {
  try {
    const wantAuto = document.getElementById('set_autostart').checked;
    if (window.vnDesktop && window.vnDesktop.setAutostart) {
      const r = await window.vnDesktop.setAutostart(wantAuto);
      if (!r || !r.ok) throw new Error((r && r.error) || '系统开机启动项设置失败');
    }
    await api('/api/config', 'POST', {
      autostart: wantAuto,
      pause_on_popup: document.getElementById('set_pause').checked,
      resume_after_popup: document.getElementById('set_resume').checked,
    });
    toast('开关已保存');
  } catch (e) { toast('保存失败：' + e.message); }
}

async function openLogsFolder() {
  try { await api('/api/open_folder', 'POST', { what: 'logs' }); } catch (e) { toast(e.message); }
}

// ---------------- ONBOARDING WIZARD ----------------

function initObDraft() {
  const c = state.config || {};
  const ai = c.ai || {};
  state.obDraft = {
    notes_dir: c.notes_dir || '',
    video_root: c.video_root || '',
    local_player: c.local_player || 'auto',
    web_single_pack_mode: c.web_single_pack_mode || 'up',
    useAi: (ai.api_key && ai.model) ? 'yes' : 'later',
    ai_base_url: ai.base_url || '',
    ai_api_key: ai.api_key || '',
    ai_model: ai.model || '',
    ai_user_profile: ai.user_profile || '',
  };
}

function openOnboarding(step = 0) {
  initObDraft();
  document.getElementById('onboardingOverlay').classList.add('show');
  renderObStep(step);
}
document.getElementById('btnOpenOnboarding').addEventListener('click', () => openOnboarding(0));

function obStep(delta) {
  if (obPollTimer) { clearInterval(obPollTimer); obPollTimer = null; }
  if (delta > 0 && state.obStepIdx === 4) {
    finishOnboarding(false);
    return;
  }
  const next = state.obStepIdx + delta;
  if (delta > 0) {
    if (state.obStepIdx === 1 && !document.getElementById('obNotesDir')?.value.trim()) {
      toast('请先给笔记选一个保存文件夹（默认位置已填好，也可以自己选）');
      return;
    }
    saveStepDraft();
  }
  if (next < 0 || next > 4) return;
  renderObStep(next);
}

function renderObStep(idx) {
  state.obStepIdx = idx;
  document.querySelectorAll('#obStepsBar .step-pill').forEach((p, i) => {
    p.classList.toggle('active', i === idx);
    p.classList.toggle('done', i < idx);
  });
  document.getElementById('obPrevBtn').style.visibility = idx === 0 ? 'hidden' : 'visible';
  document.getElementById('obNextBtn').textContent = idx === 4 ? '完成设置，进入工作台 ✓' : '下一步 →';
  document.getElementById('obFootHint').textContent = idx === 3
    ? '只看本地视频可直接点「下一步」跳过插件'
    : '可随时点右上角「新手引导」重新打开';

  const d = state.obDraft;
  const body = document.getElementById('obBody');
  const extDir = (state.meta && state.meta.extension_dir) || '';
  const isWin = getPlatform() === 'win32';
  const isMac = isMacPlatform();
  const sep = isWin ? '\\' : '/';

  if (idx === 0) {
    body.innerHTML = `
      <div class="ob-hero">
        <div style="font-size:12px;color:#8fb2ff;letter-spacing:2px;font-weight:700">VIDEONOTES · 让看视频学习不再手忙脚乱</div>
        <h2>每一帧精彩操作，都能一秒留下来</h2>
        <p>看教程时老师手速太快跟不上？帧记帮你把「干净截图 + 精确时间点 + 你的想法或疑问」<br>一秒写进普通 Markdown 文件，随时一键跳回视频原位置。</p>
      </div>
      <div class="feat-grid">
        <div class="feat-card"><div class="feat-ico">📸</div><div><div class="feat-t">原画截图，干净无遮挡</div><div class="feat-d">网页抓视频解码原画，不带弹幕、进度条和按钮；本地播放器直接抓解码帧。</div></div></div>
        <div class="feat-card"><div class="feat-ico">⌨</div><div><div class="feat-t">平时零打扰，按一下才出现</div><div class="feat-d">页面上没有任何常驻侧边栏。快捷键一键秒截或弹浮框，写完自动继续播放。</div></div></div>
        <div class="feat-card"><div class="feat-ico">❓</div><div><div class="feat-t">疑问攒着问 AI（完全可选）</div><div class="feat-d">可填你自己的视觉模型 API，也可不配 Key：攒下疑问交给本地 AI 助手免费解答。</div></div></div>
        <div class="feat-card"><div class="feat-ico">🗂</div><div><div class="feat-t">自动归包，直达 Markdown / Obsidian</div><div class="feat-d">按课程/UP主/目录自动分包存成 .md，绝不覆盖你手改的内容，Obsidian 直接可用。</div></div></div>
      </div>
      <div class="flow-bar">
        <div class="flow-step">▶<br>看视频</div><div class="flow-arrow">→</div>
        <div class="flow-step">⌨<br>按快捷键</div><div class="flow-arrow">→</div>
        <div class="flow-step">📸<br>截图+时间戳</div><div class="flow-arrow">→</div>
        <div class="flow-step">📝<br>写心得或存疑问</div><div class="flow-arrow">→</div>
        <div class="flow-step">📚<br>自动分包存 .md</div>
      </div>
      <div class="card-sub" style="text-align:center;margin-top:16px;margin-bottom:0">本地运行 · 无订阅月租 · 两种来源：网页视频（配自带浏览器插件）或本地视频（配 PotPlayer / MPV）</div>
    `;
  } else if (idx === 1) {
    body.innerHTML = `
      <h2 style="margin:0 0 10px">选一个「笔记保存文件夹」</h2>
      <div class="card-sub">以后每条视频笔记和截图都会放进这个文件夹里的各个分类子文件夹。已经为你填了默认位置，直接用也可以。</div>
      <label class="f-label">笔记保存文件夹</label>
      <div class="row">
        <input type="text" id="obNotesDir" value="${escapeHtml(d.notes_dir)}" placeholder="点右边「选择文件夹」挑一个位置" oninput="checkObNotesDir()">
        <button class="btn" onclick="browseIntoOb('obNotesDir')">📁 选择文件夹…</button>
      </div>
      <div id="obNotesDirInfo" class="f-help" style="margin-top:10px"></div>
      <div class="card" style="margin-top:18px;background:#121a2c">
        <div style="font-weight:600;margin-bottom:6px">💡 想用 Obsidian 或跨电脑同步？</div>
        <div class="card-sub" style="margin:0">直接选你 Obsidian 仓库里的一个子文件夹（例如 <code>仓库路径${sep}视频笔记</code>），笔记就能跟着仓库的 Git 同步到别的电脑。之后在 Obsidian 里手改笔记也不会被工具覆盖。</div>
      </div>
    `;
    checkObNotesDir();
  } else if (idx === 2) {
    const potDetected = state.meta?.potplayer_detected || '';
    const mpvDetected = state.meta?.mpv_detected || '';
    const potCard = isWin ? `
      <div class="opt-card ${d.local_player === 'potplayer' ? 'selected' : ''}" onclick="pickObPlayer('potplayer')">
        <input type="radio" name="obp" ${d.local_player === 'potplayer' ? 'checked' : ''} onclick="event.stopPropagation();pickObPlayer('potplayer')">
        <div><div class="opt-t">PotPlayer（仅 Windows）</div><div class="opt-d">当前检测：${potDetected ? escapeHtml(potDetected) + ' ✓' : '未自动检测到（可稍后在设置里填路径）'}</div></div>
      </div>` : '';
    body.innerHTML = `
      <h2 style="margin:0 0 8px">本地视频联动（只看网页视频可直接「下一步」）</h2>
      <div class="card-sub">本地视频继续用你自己的播放器播放，帧记在后台负责暂停、抓原画、读时间和跳转，不需要给播放器装任何插件。</div>
      <div class="opt-card ${d.local_player === 'auto' ? 'selected' : ''}" onclick="pickObPlayer('auto')">
        <input type="radio" name="obp" ${d.local_player === 'auto' ? 'checked' : ''} onclick="event.stopPropagation();pickObPlayer('auto')">
        <div><div class="opt-t">自动选择（推荐）</div><div class="opt-d">优先联动当前正在运行的播放器；都没开时优先用已安装的 ${isWin ? 'PotPlayer，其次 MPV' : 'MPV'}。</div></div>
      </div>
      ${potCard}
      <div class="opt-card ${d.local_player === 'mpv' ? 'selected' : ''}" onclick="pickObPlayer('mpv')">
        <input type="radio" name="obp" ${d.local_player === 'mpv' ? 'checked' : ''} onclick="event.stopPropagation();pickObPlayer('mpv')">
        <div style="flex:1">
          <div class="opt-t">MPV（Windows / macOS / Linux 通用）</div>
          <div class="opt-d">当前检测：${mpvDetected ? escapeHtml(mpvDetected) + ' ✓' : '未自动检测到，请先安装 MPV（如 macOS: brew install mpv）'}</div>
          <div class="opt-d" style="margin-top:6px;color:#f2d38b">注意：双击普通图标打开的 MPV 默认不带控制接口。装好后点下面任一按钮打通联动（只需一次或按需）：</div>
          <div class="row" style="margin-top:8px;gap:8px;flex-wrap:wrap" onclick="event.stopPropagation()">
            <button class="btn secondary sm" onclick="obLaunchMpvIpc()">以联动模式启动 MPV</button>
            <button class="btn secondary sm" onclick="obEnableMpvConf()">让以后打开的 MPV 都支持联动</button>
          </div>
          <div class="f-help" id="obMpvMsg" style="margin-top:6px"></div>
        </div>
      </div>
      <label class="f-label">本地视频总目录 video_root（可选，方便换电脑后仍能点开跳转）</label>
      <div class="row">
        <input type="text" id="obVideoRoot" value="${escapeHtml(d.video_root)}" placeholder="${isWin ? '例如 D:\\学习视频（不填也能正常使用）' : '例如 ~/Videos/Courses（不填也能正常使用）'}">
        <button class="btn secondary" onclick="browseIntoOb('obVideoRoot')">选择文件夹…</button>
      </div>
    `;
  } else if (idx === 3) {
    const br = state.obExtBrowser || 'auto';
    const brInfo = {
      auto: { label: '自动检测', url: 'chrome://extensions', devPos: '右上角（Chrome）或左下角（Edge）' },
      chrome: { label: 'Chrome', url: 'chrome://extensions', devPos: '右上角' },
      edge: { label: 'Edge', url: 'edge://extensions', devPos: '左下角' },
      brave: { label: 'Brave', url: 'brave://extensions', devPos: '右上角' },
    }[br] || { label: 'Chrome', url: 'chrome://extensions', devPos: '右上角' };

    const step3Tip = isMac
      ? '点「加载未打包的扩展程序」后，在弹窗里按 <kbd>Command</kbd>+<kbd>Shift</kbd>+<kbd>G</kbd>，粘贴下面的路径回车前往，再点「选择」按钮。'
      : '点「加载未打包的扩展程序」后，在弹出窗口的<strong>地址栏</strong>粘贴下面的路径并按<strong>回车</strong>进入该目录，然后点击右下角的<strong>「选择文件夹」</strong>按钮。';

    body.innerHTML = `
      <h2 style="margin:0 0 8px">看网页视频？装一下配套浏览器插件</h2>
      <div class="card-sub" style="line-height:1.65">
        这个插件<strong>已经随软件自带</strong>，就在你电脑下面这个固定目录里（不是第三方插件，也不用花钱）。它负责网页视频的原画截图、弹出浮框和抓字幕。<br>
        <b>只有看 B站 / YouTube 等网页视频才需要装。</b>如果你只用本地播放器看视频，直接点右下角「下一步」跳过即可，首页显示「未连接」不影响任何本地功能。
      </div>

      <div class="row" style="margin-top:12px;flex-wrap:wrap;align-items:center;gap:8px">
        <span style="font-size:12px;color:var(--muted)">你的浏览器：</span>
        ${['auto', 'chrome', 'edge', 'brave'].map(k => `<button class="btn ${br === k ? '' : 'secondary'} sm" onclick="setObExtBrowser('${k}')">${{ auto: '自动检测', chrome: 'Chrome', edge: 'Edge', brave: 'Brave' }[k]}</button>`).join('')}
      </div>

      <div class="ext-step"><div class="ext-num">1</div><div style="flex:1"><div class="ext-st">打开「${escapeHtml(brInfo.label)}」扩展管理页</div>
        <div class="ext-sd" style="margin-top:6px">点 <button class="btn sm" onclick="openExtPageBtn('${br}')">一键打开扩展管理页</button>（若浏览器没反应或被拦截，手动复制这个地址到地址栏打开：<code style="user-select:all">${escapeHtml(brInfo.url)}</code>）</div>
        <div class="f-help" style="margin-top:4px">用 360极速 / Arc 等其他 Chromium 浏览器？同样复制 <code>chrome://extensions</code> 到地址栏打开即可。</div>
      </div></div>
      <div class="ext-step"><div class="ext-num">2</div><div><div class="ext-st">打开「开发者模式」开关</div><div class="ext-sd">开关位置在扩展管理页的${escapeHtml(brInfo.devPos)}。打开后页面上方会出现「加载未打包的扩展程序」按钮。</div></div></div>
      <div class="ext-step"><div class="ext-num">3</div><div style="flex:1"><div class="ext-st">加载这个扩展文件夹</div>
        <div class="ext-sd">${step3Tip}</div>
        <div class="row" style="margin-top:8px;flex-wrap:wrap">
          <div class="code-pill" style="flex:1;min-width:260px;user-select:all">${escapeHtml(extDir)}</div>
          <button class="btn sm" onclick="copyExtPath()">复制路径</button>
          <button class="btn secondary sm" onclick="openExtInFolder()">在文件管理器中定位</button>
        </div>
        <div class="f-help" style="margin-top:6px">这个目录由软件自动维护，放在系统用户目录下，移动或删除项目源码都不会弄坏插件。以后软件升级了插件文件，只需到扩展管理页点一下 VideoNotes 卡片上的刷新按钮。</div>
      </div></div>
      <div class="ext-step"><div class="ext-num">4</div><div><div class="ext-st">刷新你的视频网页（按 F5）</div><div class="ext-sd">已经开着的 B站 / YouTube 页面需要刷新一次才会生效。平时网页上看不到它，保持干净。</div></div></div>
      <div class="ext-live" id="obExtLive">⏳ 正在检测插件连接状态…（装好并刷新视频页后这里会自动变绿，无需手动刷新本窗口）</div>
    `;
    pollObExtStatus();
  } else if (idx === 4) {
    const aiReady = !!(state.config?.ai?.api_key && state.config?.ai?.model && state.config?.ai?.base_url);
    body.innerHTML = `
      <h2 style="margin:0 0 8px">最后一步：要不要开启「AI 帮你看疑问」？</h2>
      <div class="card-sub">老师按了个键没看清？记为疑问后，AI 会结合截图和前后字幕分析按了什么键、是什么意思。AI 完全是可选项，不配也能正常用所有截图和笔记功能。</div>

      <div class="opt-card ${d.useAi === 'yes' ? 'selected' : ''}" onclick="pickObAi('yes')">
        <input type="radio" name="obai" ${d.useAi === 'yes' ? 'checked' : ''} onclick="event.stopPropagation();pickObAi('yes')">
        <div style="flex:1">
          <div class="opt-t">填自己的视觉模型 API Key（按次计费、无月租）${aiReady ? '<span class="st-ok" style="margin-left:8px">当前已配置模型</span>' : ''}</div>
          <div class="opt-d">${aiReady ? `当前模型：<b>${escapeHtml(d.ai_model || '')}</b>` : '支持任意 OpenAI 兼容的视觉模型接口（Kimi / 通义千问 VL / 智谱 GLM-4V / GPT 等），帧记不捆绑任何账号。'}</div>
          <div id="obAiBox" style="margin-top:12px;display:${d.useAi === 'yes' ? 'block' : 'none'}">
            <details class="adv" ${!aiReady ? 'open' : ''}>
              <summary>${aiReady ? '查看或修改模型 / API Key（一般不用动）' : '展开填写接口地址、API Key 和模型名'}</summary>
              <div class="row" style="margin-top:8px;gap:6px;flex-wrap:wrap">
                <button class="btn secondary sm" onclick="obPreset('moonshot')">Kimi</button>
                <button class="btn secondary sm" onclick="obPreset('dashscope')">通义千问 VL</button>
                <button class="btn secondary sm" onclick="obPreset('zhipu')">智谱 GLM-4V</button>
                <button class="btn secondary sm" onclick="obPreset('openai')">OpenAI</button>
                <button class="btn secondary sm" onclick="obPreset('siliconflow')">硅基流动</button>
              </div>
              <label class="f-label">Base URL（OpenAI 兼容接口，需支持图片输入）</label>
              <input type="text" id="obAiBase" value="${escapeHtml(d.ai_base_url)}" placeholder="https://api.moonshot.cn/v1">
              <label class="f-label">API Key</label>
              <input type="password" id="obAiKey" value="${escapeHtml(d.ai_api_key)}" placeholder="sk-...">
              <label class="f-label">模型 Model（必须支持看图，如 kimi-latest / qwen-vl-plus / glm-4v-flash）</label>
              <input type="text" id="obAiModel" value="${escapeHtml(d.ai_model)}">
              <label class="f-label">你的学习背景（可选，让 AI 解释时更贴合你的基础）</label>
              <input type="text" id="obAiProfile" value="${escapeHtml(d.ai_user_profile)}" placeholder="例如：零基础学 Blender / 有编程基础转行 3D（可留空）">
            </details>
            <div class="row" style="margin-top:10px">
              <button class="btn secondary sm" onclick="testObAi()">测试一下 AI 能不能看图</button>
            </div>
            <div class="f-help" id="obAiTestRes" style="margin-top:8px"></div>
          </div>
        </div>
      </div>

      <div class="opt-card ${d.useAi === 'later' ? 'selected' : ''}" onclick="pickObAi('later')">
        <input type="radio" name="obai" ${d.useAi === 'later' ? 'checked' : ''} onclick="event.stopPropagation();pickObAi('later')">
        <div><div class="opt-t">暂不配 API Key，免费攒疑问稍后解答</div><div class="opt-d">截图、记笔记、记疑问、时间戳跳转全部正常用。攒下的疑问随时可以在 AI 中心点「复制提示词给本地 AI 助手」，交给 Kimi Code / Claude Code 等免费批量解答，答案也会写回 .md。</div></div>
      </div>
    `;
    document.getElementById('obFootHint').textContent = '点「完成」立即进入工作台开始记笔记';
  }
}

function setObExtBrowser(br) { state.obExtBrowser = br; renderObStep(3); }

function pickObPlayer(val) {
  state.obDraft.video_root = document.getElementById('obVideoRoot')?.value.trim() || state.obDraft.video_root;
  state.obDraft.local_player = val;
  renderObStep(2);
}

async function obLaunchMpvIpc() {
  const el = document.getElementById('obMpvMsg');
  try {
    await api('/api/config', 'POST', { local_player: 'mpv' });
    state.config.local_player = 'mpv';
    state.obDraft.local_player = 'mpv';
    el.textContent = '正在启动 MPV…';
    await api('/api/player/launch_mpv_ipc', 'POST', {});
    el.textContent = '✓ MPV 已带联动接口启动，现在可以直接播放视频试截图了。';
  } catch (e) { el.textContent = '启动失败：' + e.message + '（请先安装 MPV 或在设置里填路径）'; }
}

async function obEnableMpvConf() {
  if (!confirm('将在你的 MPV 配置文件 mpv.conf 中追加一行 input-ipc-server 配置（保留原有配置），让以后双击图标打开的 MPV 也能被帧记控制。确定继续？')) return;
  const el = document.getElementById('obMpvMsg');
  try {
    const r = await api('/api/player/enable_mpv_ipc_conf', 'POST', {});
    el.textContent = `✓ 已写入 ${r.config_file}，下次启动 MPV 起自动生效。`;
  } catch (e) { el.textContent = '写入失败：' + e.message; }
}

function pickObAi(val) { readObAiInputs(); state.obDraft.useAi = val; renderObStep(4); }

function readObAiInputs() {
  if (document.getElementById('obAiBase')) state.obDraft.ai_base_url = document.getElementById('obAiBase').value.trim();
  if (document.getElementById('obAiKey')) state.obDraft.ai_api_key = document.getElementById('obAiKey').value.trim();
  if (document.getElementById('obAiModel')) state.obDraft.ai_model = document.getElementById('obAiModel').value.trim();
  if (document.getElementById('obAiProfile')) state.obDraft.ai_user_profile = document.getElementById('obAiProfile').value.trim();
}

function obPreset(name) {
  readObAiInputs();
  const map = {
    moonshot: ['https://api.moonshot.cn/v1', 'kimi-latest'],
    dashscope: ['https://dashscope.aliyuncs.com/compatible-mode/v1', 'qwen-vl-plus'],
    zhipu: ['https://open.bigmodel.cn/api/paas/v4', 'glm-4v-flash'],
    openai: ['https://api.openai.com/v1', 'gpt-4o-mini'],
    siliconflow: ['https://api.siliconflow.cn/v1', 'Qwen/Qwen2.5-VL-72B-Instruct'],
  };
  if (map[name]) {
    state.obDraft.ai_base_url = map[name][0];
    state.obDraft.ai_model = map[name][1];
  }
  renderObStep(4);
}

async function testObAi() {
  readObAiInputs();
  const res = document.getElementById('obAiTestRes');
  res.textContent = '正在发送测试图…';
  res.style.color = 'var(--muted)';
  try {
    await saveObAiToServer();
    const t = await api('/api/test_ai', 'POST', {});
    res.textContent = `✓ 测试成功！模型回答：“${t.reply}”（看图能力正常）`;
    res.style.color = 'var(--green)';
  } catch (e) {
    res.textContent = '测试失败：' + e.message;
    res.style.color = 'var(--red)';
  }
}

async function saveObAiToServer() {
  readObAiInputs();
  await api('/api/config', 'POST', {
    ai: {
      base_url: state.obDraft.ai_base_url,
      api_key: state.obDraft.ai_api_key,
      model: state.obDraft.ai_model,
      user_profile: state.obDraft.ai_user_profile,
    },
  });
  await loadBase();
}

async function saveStepDraft() {
  try {
    if (state.obStepIdx === 1) {
      const nd = document.getElementById('obNotesDir').value.trim();
      state.obDraft.notes_dir = nd;
      await api('/api/config', 'POST', { notes_dir: nd });
      state.config.notes_dir = nd;
    } else if (state.obStepIdx === 2) {
      state.obDraft.video_root = document.getElementById('obVideoRoot').value.trim();
      await api('/api/config', 'POST', { local_player: state.obDraft.local_player, video_root: state.obDraft.video_root });
      state.config.local_player = state.obDraft.local_player;
      state.config.video_root = state.obDraft.video_root;
    } else if (state.obStepIdx === 4 && state.obDraft.useAi === 'yes') {
      await saveObAiToServer();
    }
  } catch (e) { console.warn('step draft save:', e); }
}

async function finishOnboarding(skipped = false) {
  if (obPollTimer) { clearInterval(obPollTimer); obPollTimer = null; }
  try {
    if (!skipped) {
      await saveStepDraft();
      if (state.obStepIdx === 4 && state.obDraft.useAi === 'yes') {
        if (!state.obDraft.ai_api_key && state.obDraft.useAi === 'yes') {
          toast('未填写 API Key，已保留本地记录功能，稍后可随时在设置里补填');
        } else {
          await saveObAiToServer();
        }
      }
    }
    await api('/api/config', 'POST', { onboarding_done: true });
    state.config.onboarding_done = true;
  } catch (e) {}
  document.getElementById('onboardingOverlay').classList.remove('show');
  switchTab('home');
}

function browseIntoOb(inputId) {
  if (window.vnDesktop) {
    const cur = document.getElementById(inputId).value.trim();
    window.vnDesktop.chooseDirectory(cur || undefined).then(p => {
      if (p) { document.getElementById(inputId).value = p; if (inputId === 'obNotesDir') checkObNotesDir(); }
    });
  } else {
    document.getElementById(inputId).focus();
    toast('网页预览模式下请直接粘贴路径');
  }
}

let dirCheckTimer = null;
function checkObNotesDir() {
  clearTimeout(dirCheckTimer);
  dirCheckTimer = setTimeout(async () => {
    const el = document.getElementById('obNotesDir');
    const info = document.getElementById('obNotesDirInfo');
    if (!el || !info) return;
    const val = el.value.trim();
    if (!val) { info.textContent = '请输入或选择一个文件夹路径。'; info.style.color = 'var(--amber)'; return; }
    try {
      const r = await api('/api/check_path', 'POST', { path: val });
      if (r.is_obsidian) {
        info.innerHTML = `✓ 这里位于一个 <b>Obsidian 仓库</b>内，笔记会自动分包存放并可跟随仓库同步。`;
        info.style.color = 'var(--green)';
      } else if (r.is_dir) {
        info.innerHTML = `✓ 文件夹已存在（含子目录现有 ${r.md_count} 个 .md 文件），后续视频笔记会自动在这里分包建子文件夹（只写带 VideoNotes 标记的文件）。`;
        info.style.color = 'var(--green)';
      } else {
        info.textContent = '这是一个新文件夹路径，记下第一条笔记时会自动创建。';
        info.style.color = 'var(--muted)';
      }
    } catch (e) {}
  }, 250);
}

function pollObExtStatus() {
  if (obPollTimer) clearInterval(obPollTimer);
  const check = async () => {
    try {
      const h = await api('/api/health');
      const box = document.getElementById('obExtLive');
      if (!box) return;
      const hkText = String((state.config?.hotkeys || {}).note || 'ctrl+alt+n').toUpperCase();
      if (h.ext_connected) {
        box.className = 'ext-live connected';
        box.textContent = `✓ 已检测到网页插件连接成功！现在去 B站 / YouTube 视频页按 ${hkText} 就能弹出笔记浮框了。`;
      } else {
        box.className = 'ext-live';
        box.textContent = '⏳ 等待插件连接中…（完成上面 4 步并刷新一个视频网页后，这里会自动变绿。只记本地视频可直接点下一步）';
      }
    } catch (e) {}
  };
  check();
  obPollTimer = setInterval(check, 2000);
}

async function openExtPageBtn(browser) {
  const target = browser || state.obExtBrowser || 'auto';
  if (window.vnDesktop) {
    const r = await window.vnDesktop.openExtensionsPage(target);
    if (!r.ok) toast(r.error || '未能自动打开，请手动复制扩展管理页地址到浏览器打开', 5000);
  } else {
    toast('桌面 App 外请手动在地址栏输入扩展管理页地址（如 chrome://extensions）', 4500);
  }
}

function copyExtPath() {
  const dir = (state.meta && state.meta.extension_dir) || '';
  copyTextSmart(dir).then(() => toast('已复制扩展路径！去弹出的文件夹窗口地址栏粘贴后按回车即可', 4500));
}

function openExtInFolder() {
  const dir = (state.meta && state.meta.extension_dir) || '';
  if (window.vnDesktop && window.vnDesktop.showItemInFolder) {
    window.vnDesktop.showItemInFolder(dir);
  } else {
    api('/api/open_folder', 'POST', { path: dir }).catch(() => {});
  }
}

async function finishOnboardingSafe() { await finishOnboarding(false); }
window.finishOnboarding = finishOnboarding;

// Electron navigation from tray
if (window.vnDesktop && window.vnDesktop.onNavigateTab) {
  window.vnDesktop.onNavigateTab((tab) => {
    if (tab === 'guide') openOnboarding(0);
    else switchTab(tab || 'home');
  });
}

// Boot
(async function boot() {
  try {
    await loadBase();
    await refreshHome();
    await loadAiInbox();
    if (!state.config.onboarding_done) {
      setTimeout(() => openOnboarding(0), 250);
    }
  } catch (e) {
    toast('初始化失败：' + e.message, 8000);
  }
  setInterval(refreshHealthOnly, 10000);
})();
