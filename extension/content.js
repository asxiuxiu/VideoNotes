(function () {
  if (window.__videoNotesLoaded) return;
  window.__videoNotesLoaded = true;

  let shadow = null;
  let popupState = null;
  let drawerEl = null;
  let hotkeysCache = { screenshot: 'ctrl+alt+s', note: 'ctrl+alt+n', question: 'ctrl+alt+q', panel: 'ctrl+alt+j' };
  let lastTrigger = { action: '', ts: 0 };

  function ensureShadow() {
    if (shadow && shadow.host && shadow.host.isConnected) return shadow;
    const host = document.createElement('div');
    host.id = 'vn-video-notes-host';
    host.style.cssText = 'position:fixed;top:0;left:0;width:0;height:0;z-index:2147483647;pointer-events:none;';
    (document.documentElement || document.body).appendChild(host);
    shadow = host.attachShadow({ mode: 'open' });
    const style = document.createElement('style');
    style.textContent = CSS_TEXT;
    shadow.appendChild(style);
    return shadow;
  }

  function api(path, method = 'GET', body = null) {
    return new Promise((resolve, reject) => {
      try {
        chrome.runtime.sendMessage({ type: 'API', method, path, body }, (r) => {
          if (chrome.runtime.lastError) {
            reject(new Error(chrome.runtime.lastError.message));
            return;
          }
          if (r && r.ok) resolve(r.data);
          else reject(new Error((r && (r.error || (r.data && r.data.error))) || '请求失败'));
        });
      } catch (e) {
        reject(e);
      }
    });
  }

  function captureTabFallback() {
    return new Promise((resolve) => {
      chrome.runtime.sendMessage({ type: 'CAPTURE_TAB_FALLBACK' }, (r) => {
        resolve(r && r.ok ? r.dataUrl : null);
      });
    });
  }

  function getVideo() {
    const vids = Array.from(document.querySelectorAll('video'));
    let best = null, bestArea = 0;
    for (const v of vids) {
      const r = v.getBoundingClientRect();
      if (r.width < 120 || r.height < 80) continue;
      const st = getComputedStyle(v);
      if (st.visibility === 'hidden' || st.display === 'none' || Number(st.opacity) === 0) continue;
      const area = r.width * r.height;
      if (area > bestArea) { bestArea = area; best = v; }
    }
    return best;
  }

  function fmtTime(t) {
    t = Math.max(0, Math.round(t * 10) / 10);
    const h = Math.floor(t / 3600);
    const m = Math.floor((t % 3600) / 60);
    const s = t % 60;
    const ss = s.toFixed(1).padStart(4, '0');
    if (h > 0) return String(h).padStart(2, '0') + ':' + String(m).padStart(2, '0') + ':' + ss;
    return String(m).padStart(2, '0') + ':' + ss;
  }

  function canonicalUrl(rawUrl) {
    try {
      const u = new URL(rawUrl || location.href);
      const host = u.hostname.toLowerCase();
      if (host.includes('bilibili.com')) {
        const m = u.pathname.match(/(BV[0-9A-Za-z]+|av\d+)/);
        if (m) {
          let clean = 'https://www.bilibili.com/video/' + m[1] + '/';
          const p = u.searchParams.get('p');
          if (p && p !== '1' && /^\d+$/.test(p)) clean += '?p=' + parseInt(p, 10);
          return clean;
        }
      }
      if (host.includes('youtube.com') || host.includes('youtu.be')) {
        let vid = u.searchParams.get('v');
        if (!vid && host.includes('youtu.be')) vid = u.pathname.split('/').filter(Boolean)[0];
        if (vid) return 'https://www.youtube.com/watch?v=' + vid;
      }
      u.searchParams.delete('t');
      u.searchParams.delete('start');
      u.searchParams.delete('spm_id_from');
      u.searchParams.delete('vd_source');
      u.hash = '';
      return u.toString();
    } catch (e) {
      return rawUrl || location.href;
    }
  }

  function cleanTitle() {
    let t = document.title || '网页视频';
    t = t.replace(/_哔哩哔哩.*$/, '').replace(/\s*-\s*YouTube$/i, '').trim();
    try {
      const u = new URL(location.href);
      const p = parseInt(u.searchParams.get('p') || '1', 10);
      const pages = window.__INITIAL_STATE__ && window.__INITIAL_STATE__.videoData && window.__INITIAL_STATE__.videoData.pages;
      if (p > 1 && pages && pages[p - 1] && pages[p - 1].part) {
        t += ' P' + p + ' ' + String(pages[p - 1].part).slice(0, 40);
      } else if (p > 1) {
        t += ' P' + p;
      }
    } catch (e) {}
    return t || '网页视频';
  }

  let webSinglePackMode = 'up';

  function getPackInfo() {
    const cleanT = cleanTitle();
    try {
      const host = location.hostname.toLowerCase();
      const u = new URL(location.href);
      if (host.includes('bilibili.com')) {
        const vd = (window.__INITIAL_STATE__ && window.__INITIAL_STATE__.videoData) || {};
        const pages = vd.pages || [];
        const p = parseInt(u.searchParams.get('p') || '1', 10);
        const pageInfo = pages[p - 1] || null;
        const season = vd.ugc_season && vd.ugc_season.title;
        const owner = (vd.owner && vd.owner.name) || '';
        const mainTitle = (vd.title || cleanT).replace(/_哔哩哔哩.*$/, '').trim();
        const partName = (pageInfo && pageInfo.part) || '';
        if (season) {
          return { pack: season, filename_hint: partName ? ('P' + String(p).padStart(2, '0') + '_' + partName) : mainTitle };
        }
        if (pages.length > 1 || p > 1) {
          return { pack: mainTitle, filename_hint: 'P' + String(p).padStart(2, '0') + (partName ? '_' + partName : '') };
        }
        const singlePack = (webSinglePackMode === 'title') ? mainTitle : (owner || 'B站单集');
        return { pack: singlePack, filename_hint: mainTitle };
      }
      if (host.includes('youtube.com')) {
        const chEl = document.querySelector('#owner-name a') || document.querySelector('ytd-channel-name a');
        const ch = chEl ? chEl.textContent.trim() : '';
        return { pack: ch || 'YouTube', filename_hint: cleanT };
      }
      return { pack: host.replace(/^www\./, ''), filename_hint: cleanT };
    } catch (e) {
      return { pack: location.hostname.replace(/^www\./, ''), filename_hint: cleanT };
    }
  }

  async function fetchJsonTimeout(url, timeoutMs = 2500) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const r = await fetch(url, { signal: ctrl.signal, credentials: 'include' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return await r.json();
    } finally {
      clearTimeout(timer);
    }
  }

  async function getSubtitleContext(t) {
    try {
      const host = location.hostname.toLowerCase();
      if (host.includes('bilibili.com')) {
        const tracks = window.__playinfo__ && window.__playinfo__.data && window.__playinfo__.data.subtitle
          && window.__playinfo__.data.subtitle.subtitles;
        let url = null;
        if (tracks && tracks.length) {
          const tr = tracks.find(x => (x.lan || '').includes('zh')) || tracks[0];
          url = tr.subtitle_url;
          if (url && url.startsWith('//')) url = 'https:' + url;
        }
        if (!url) {
          const u = new URL(location.href);
          const m = u.pathname.match(/(BV[0-9A-Za-z]+)/);
          const bvid = m ? m[1] : null;
          const initData = window.__INITIAL_STATE__ && window.__INITIAL_STATE__.videoData;
          const p = parseInt(u.searchParams.get('p') || '1', 10);
          const cid = initData && initData.pages && initData.pages[p - 1] ? initData.pages[p - 1].cid : (initData ? initData.cid : null);
          if (bvid && cid) {
            const info = await fetchJsonTimeout(`https://api.bilibili.com/x/player/v2?bvid=${bvid}&cid=${cid}`, 2500);
            const subs = info && info.data && info.data.subtitle && info.data.subtitle.subtitles;
            if (subs && subs.length) {
              const tr = subs.find(x => (x.lan || '').includes('zh')) || subs[0];
              url = tr.subtitle_url;
              if (url && url.startsWith('//')) url = 'https:' + url;
            }
          }
        }
        if (url) {
          const sub = await fetchJsonTimeout(url, 3000);
          const body = (sub && sub.body) || [];
          const lo = t - 30, hi = t + 30;
          const lines = [];
          for (const b of body) {
            if (b.to >= lo && b.from <= hi && b.content) lines.push(b.content.trim());
          }
          return lines.join(' ').slice(0, 1200);
        }
      } else if (host.includes('youtube.com')) {
        const tracks = window.ytInitialPlayerResponse && window.ytInitialPlayerResponse.captions
          && window.ytInitialPlayerResponse.captions.playerCaptionsTracklistRenderer
          && window.ytInitialPlayerResponse.captions.playerCaptionsTracklistRenderer.captionTracks;
        if (tracks && tracks.length) {
          const tr = tracks.find(x => (x.languageCode || '').startsWith('zh')) || tracks[0];
          const data = await fetchJsonTimeout(tr.baseUrl + '&fmt=json3', 3000);
          const events = (data && data.events) || [];
          const lo = t * 1000 - 30000, hi = t * 1000 + 30000;
          const parts = [];
          for (const ev of events) {
            const st = ev.tStartMs || 0, en = st + (ev.dDurationMs || 0);
            if (!ev.segs || en < lo || st > hi) continue;
            const txt = ev.segs.map(s => s.utf8 || '').join('').replace(/\s+/g, ' ').trim();
            if (txt) parts.push(txt);
          }
          return parts.join(' ').slice(0, 1200);
        }
      }
    } catch (e) {
      // Subtitle fetch is best-effort only
    }
    return '';
  }

  async function captureFrameDataUrl(video) {
    if (video && video.videoWidth > 0 && video.readyState >= 2) {
      try {
        const c = document.createElement('canvas');
        c.width = video.videoWidth;
        c.height = video.videoHeight;
        const ctx = c.getContext('2d');
        ctx.drawImage(video, 0, 0, c.width, c.height);
        const out = c.toDataURL('image/jpeg', 0.92);
        if (out && out.length > 1000) return out;
      } catch (e) {
        // CORS / DRM taint fallback below
      }
    }
    const full = await captureTabFallback();
    if (!full || !video) return null;
    const rect = video.getBoundingClientRect();
    const img = await new Promise((res) => {
      const i = new Image();
      i.onload = () => res(i);
      i.onerror = () => res(null);
      i.src = full;
    });
    if (!img) return null;
    const sx = img.naturalWidth / window.innerWidth;
    const sy = img.naturalHeight / window.innerHeight;
    const c = document.createElement('canvas');
    c.width = Math.max(1, Math.round(rect.width * sx));
    c.height = Math.max(1, Math.round(rect.height * sy));
    c.getContext('2d').drawImage(img, rect.left * sx, rect.top * sy, rect.width * sx, rect.height * sy, 0, 0, c.width, c.height);
    return c.toDataURL('image/jpeg', 0.92);
  }

  function showToast(text, isError = false) {
    const sh = ensureShadow();
    const d = document.createElement('div');
    d.className = 'vn-toast' + (isError ? ' err' : '');
    d.style.pointerEvents = 'auto';
    d.textContent = text;
    sh.appendChild(d);
    setTimeout(() => d.remove(), 1400);
  }

  function handleTrigger(action) {
    if (!getVideo()) { showToast('当前页面未检测到视频播放器，请打开视频页再按快捷键', true); return; }
    const now = Date.now();
    if (lastTrigger.action === action && now - lastTrigger.ts < 900) return;
    lastTrigger = { action, ts: now };

    if (action === 'screenshot') doSilentScreenshot();
    else if (action === 'note') openNotePopup(false);
    else if (action === 'question') openNotePopup(true);
    else if (action === 'panel') toggleDrawer();
  }

  async function doSilentScreenshot() {
    const video = getVideo();
    if (!video) { showToast('未找到页面中的视频播放器', true); return; }
    const t = video.currentTime;
    try {
      const img = await captureFrameDataUrl(video);
      const pk = getPackInfo();
      await api('/api/web_capture', 'POST', {
        url: location.href,
        canonical_url: canonicalUrl(location.href),
        title: cleanTitle(),
        time: t,
        text: '',
        image_base64: img,
        is_question: false,
        pack: pk.pack,
        filename_hint: pk.filename_hint,
      });
      showToast('已存截图 ' + fmtTime(t));
    } catch (e) {
      showToast('截图失败：' + e.message, true);
    }
  }

  async function openNotePopup(isQuestion) {
    const sh = ensureShadow();
    if (popupState) {
      if (popupState.isQuestion === isQuestion && popupState.el) {
        const ta = popupState.el.querySelector('textarea');
        if (ta) ta.focus();
        return;
      }
      closePopup(true);
    }
    const video = getVideo();
    if (!video) { showToast('未找到页面中的视频播放器', true); return; }

    const wasPlaying = !video.paused && !video.ended;
    if (wasPlaying) video.pause();

    const box = document.createElement('div');
    box.className = 'vn-popup';
    box.style.pointerEvents = 'auto';
    box.innerHTML = `
      <div class="vn-hdr">
        <span class="vn-title">${isQuestion ? '❓ 记录疑问' : '📝 网页视频笔记'}</span>
        <span class="vn-close" title="取消关闭">×</span>
      </div>
      <div class="vn-body">
        <div class="vn-trow">
          <input class="vn-tinput" type="text" value="" />
          <button data-d="-2" class="vn-tbtn">-2s</button>
          <button data-d="-1" class="vn-tbtn">-1s</button>
          <button data-d="1" class="vn-tbtn">+1s</button>
          <span class="vn-status"></span>
        </div>
        <img class="vn-thumb" alt="" />
        <div class="vn-brow">
          <button class="vn-img-toggle">去掉图</button>
          <button class="vn-recap">重截当前画面</button>
          <button class="vn-ann">画箭头标注</button>
        </div>
        <textarea class="vn-text" rows="3" placeholder="输入这一刻的笔记…（Enter 保存，Shift+Enter 换行）"></textarea>
        <div class="vn-ai-wrap" style="display:none"><div class="vn-ai"></div></div>
        <div class="vn-brow main-btns">
          <button class="vn-save primary">保存 Enter</button>
          <button class="vn-ask accent">当场问 AI</button>
          <button class="vn-cancel ghost">取消 Esc</button>
        </div>
      </div>`;
    sh.appendChild(box);

    popupState = {
      el: box, video, isQuestion, wasPlaying, pausedByTool: wasPlaying,
      currentT: video.currentTime, image: null, hasImage: true,
      saved: null, closed: false,
    };
    positionPopup(box);
    refreshPopupThumb();
    captureAndSet(video.currentTime);
    const ta = box.querySelector('.vn-text');
    setTimeout(() => ta.focus(), 30);

    // Header drag
    const hdr = box.querySelector('.vn-hdr');
    hdr.addEventListener('pointerdown', (e) => {
      if (e.target.classList.contains('vn-close')) return;
      const sx = e.clientX, sy = e.clientY;
      const startLeft = box.offsetLeft, startTop = box.offsetTop;
      const move = (ev) => {
        box.style.left = Math.max(0, Math.min(window.innerWidth - 200, startLeft + ev.clientX - sx)) + 'px';
        box.style.top = Math.max(0, Math.min(window.innerHeight - 80, startTop + ev.clientY - sy)) + 'px';
        box.style.right = 'auto';
      };
      const up = () => {
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
    });

    box.querySelector('.vn-close').addEventListener('click', () => closePopup(true));
    box.querySelector('.vn-cancel').addEventListener('click', () => closePopup(true));
    box.querySelector('.vn-save').addEventListener('click', () => saveAndClose());
    box.querySelector('.vn-ask').addEventListener('click', () => askAiInPopup());
    box.querySelector('.vn-img-toggle').addEventListener('click', (ev) => {
      popupState.hasImage = !popupState.hasImage;
      ev.target.textContent = popupState.hasImage ? '去掉图' : '加回图';
      refreshPopupThumb();
    });
    box.querySelector('.vn-recap').addEventListener('click', () => recaptureAt(popupState.currentT));
    box.querySelector('.vn-ann').addEventListener('click', () => {
      if (!popupState.image) return;
      openAnnotator(sh, popupState.image, (newDataUrl) => {
        popupState.image = newDataUrl;
        popupState.hasImage = true;
        refreshPopupThumb();
      });
    });

    box.querySelectorAll('.vn-tbtn').forEach(btn => {
      btn.addEventListener('click', () => {
        const d = parseFloat(btn.dataset.d);
        const nt = Math.max(0, popupState.currentT + d);
        recaptureAt(nt);
      });
    });
    box.querySelector('.vn-tinput').addEventListener('change', (e) => {
      const v = parseClockInput(e.target.value, popupState.currentT);
      recaptureAt(v);
    });

    box.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        e.preventDefault(); e.stopPropagation();
        closePopup(true);
      } else if (e.key === 'Enter' && !e.shiftKey && e.target.classList.contains('vn-text')) {
        e.preventDefault(); e.stopPropagation();
        saveAndClose();
      } else if (e.key === 'Enter' && e.target.classList.contains('vn-tinput')) {
        e.preventDefault(); e.stopPropagation();
        recaptureAt(parseClockInput(e.target.value, popupState.currentT));
      }
    });

    window.addEventListener('keydown', globalEscCapture, true);
  }

  function globalEscCapture(e) {
    if (!popupState) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopImmediatePropagation();
      closePopup(true);
    }
  }

  function parseClockInput(s, fallback) {
    try {
      const p = String(s).split(':').map(Number);
      if (p.length === 2 && p.every(n => !isNaN(n))) return p[0] * 60 + p[1];
      if (p.length === 3 && p.every(n => !isNaN(n))) return p[0] * 3600 + p[1] * 60 + p[2];
      const n = parseFloat(s);
      return isNaN(n) ? fallback : n;
    } catch (e) { return fallback; }
  }

  function positionPopup(box) {
    box.updatePos = true;
    requestAnimationFrame(() => {
      const w = box.offsetWidth || 380;
      const x = Math.max(16, Math.min(window.innerWidth - w - 24, window.innerWidth - w - 48));
      box.style.left = x + 'px';
      box.style.top = '72px';
      box.style.right = 'auto';
    });
  }

  function refreshPopupThumb() {
    if (!popupState) return;
    const img = popupState.el.querySelector('.vn-thumb');
    if (popupState.image && popupState.hasImage) {
      img.src = popupState.image;
      img.style.display = 'block';
    } else {
      img.style.display = 'none';
    }
  }

  function setPopupBusy(b, msg) {
    if (!popupState) return;
    popupState.el.querySelectorAll('button').forEach(btn => btn.disabled = b);
    popupState.el.querySelector('.vn-status').textContent = msg || '';
  }

  async function captureAndSet(t) {
    if (!popupState) return;
    popupState.currentT = t;
    popupState.el.querySelector('.vn-tinput').value = fmtTime(t);
    try {
      const img = await captureFrameDataUrl(popupState.video);
      if (popupState) {
        popupState.image = img;
        popupState.hasImage = !!img;
        refreshPopupThumb();
      }
    } catch (e) {
      setPopupBusy(false, '截图失败');
    }
  }

  async function recaptureAt(t) {
    if (!popupState) return;
    const { video } = popupState;
    setPopupBusy(true, '定位中…');
    video.pause();
    await new Promise((resolve) => {
      let done = false;
      const finish = () => { if (!done) { done = true; resolve(); } };
      video.addEventListener('seeked', finish, { once: true });
      setTimeout(finish, 700);
      try { video.currentTime = Math.max(0, t); } catch (e) { finish(); }
    });
    if (!popupState) return;
    popupState.pausedByTool = true;
    await captureAndSet(video.currentTime);
    setPopupBusy(false, '已更新');
  }

  async function ensureSaved() {
    if (!popupState) return null;
    if (popupState.saved) return popupState.saved;
    const text = popupState.el.querySelector('.vn-text').value.trim();
    const pk = getPackInfo();
    const body = {
      url: location.href,
      canonical_url: canonicalUrl(location.href),
      title: cleanTitle(),
      time: popupState.currentT,
      text,
      image_base64: (popupState.image && popupState.hasImage) ? popupState.image : null,
      is_question: popupState.isQuestion,
      subtitle_context: popupState.subtitleContext || '',
      pack: pk.pack,
      filename_hint: pk.filename_hint,
    };
    const res = await api('/api/web_capture', 'POST', body);
    popupState.saved = { note_key: res.note_key, item_id: res.item_id };
    return popupState.saved;
  }

  async function saveAndClose() {
    if (!popupState) return;
    setPopupBusy(true, '保存中…');
    try {
      await ensureSaved();
      closePopup(true);
    } catch (e) {
      setPopupBusy(false, '保存失败: ' + e.message);
    }
  }

  async function askAiInPopup() {
    if (!popupState) return;
    setPopupBusy(true, '记录疑问并请求 AI…');
    const prevQuestionFlag = popupState.isQuestion;
    popupState.isQuestion = true;
    try {
      popupState.subtitleContext = await getSubtitleContext(popupState.currentT);
      popupState.saved = null; // ensure updated text & subtitle saved
      const saved = await ensureSaved();
      const res = await api('/api/ask_ai', 'POST', { note_key: saved.note_key, item_id: saved.item_id });
      const wrap = popupState.el.querySelector('.vn-ai-wrap');
      const aiDiv = popupState.el.querySelector('.vn-ai');
      wrap.style.display = 'block';
      aiDiv.textContent = 'AI 正在结合截图与字幕分析，请稍候…';
      setPopupBusy(false, 'AI 思考中…');

      const poll = async () => {
        if (!popupState || popupState.closed) return;
        try {
          const t = await api('/api/ai_task?id=' + encodeURIComponent(res.task_id));
          if (!popupState) return;
          if (t.status === 'running') {
            setTimeout(poll, 700);
          } else if (t.status === 'done') {
            aiDiv.textContent = (t.answer || '（AI 返回为空）').replace(/\*\*/g, '');
            popupState.el.querySelector('.vn-save').textContent = '看完关闭并继续';
            popupState.subtitleSaved = true;
            setPopupBusy(false, '已写入笔记');
          } else {
            aiDiv.textContent = 'AI 解答失败：' + (t.error || '未知错误');
            setPopupBusy(false, 'AI 请求失败');
          }
        } catch (e) {
          if (popupState) setTimeout(poll, 1000);
        }
      };
      poll();
    } catch (e) {
      popupState.isQuestion = prevQuestionFlag;
      setPopupBusy(false, '失败');
      const wrap = popupState.el.querySelector('.vn-ai-wrap');
      wrap.style.display = 'block';
      popupState.el.querySelector('.vn-ai').textContent = 'AI 请求失败：' + e.message;
    }
  }

  function closePopup(resume) {
    if (!popupState) return;
    const st = popupState;
    st.closed = true;
    window.removeEventListener('keydown', globalEscCapture, true);
    if (st.el && st.el.parentNode) st.el.remove();
    popupState = null;
    if (resume && st.pausedByTool && st.video) {
      try { const p = st.video.play(); if (p && p.catch) p.catch(() => {}); } catch (e) {}
    }
  }

  async function toggleDrawer() {
    ensureShadow();
    if (drawerEl) {
      drawerEl.remove();
      drawerEl = null;
      return;
    }
    const d = document.createElement('div');
    d.className = 'vn-drawer';
    d.style.pointerEvents = 'auto';
    d.innerHTML = `<div class="vn-hdr"><span class="vn-title">本集笔记</span><span class="vn-close">×</span></div>
      <div class="vn-drawer-list">加载中…</div>`;
    shadow.appendChild(d);
    drawerEl = d;
    d.querySelector('.vn-close').addEventListener('click', () => { d.remove(); drawerEl = null; });
    await refreshDrawer();
  }

  async function refreshDrawer() {
    if (!drawerEl) return;
    const list = drawerEl.querySelector('.vn-drawer-list');
    try {
      const u = encodeURIComponent(canonicalUrl(location.href));
      const r = await api('/api/web_notes?url=' + u);
      const items = r.items || [];
      drawerEl.querySelector('.vn-title').textContent = `本集笔记 (${items.length})`;
      if (!items.length) {
        list.innerHTML = '<div class="vn-empty">还没有笔记。按快捷键开始记录吧。</div>';
        return;
      }
      list.innerHTML = '';
      const video = getVideo();
      for (const it of items) {
        const row = document.createElement('div');
        row.className = 'vn-note-row';
        const tsBtn = document.createElement('button');
        tsBtn.className = 'vn-ts-btn';
        tsBtn.textContent = '▶ ' + it.time_label;
        tsBtn.onclick = () => {
          if (video && typeof it.time_sec === 'number') {
            video.currentTime = it.time_sec;
            const p = video.play(); if (p && p.catch) p.catch(() => {});
          } else if (it.jump_link) {
            window.open(it.jump_link, '_blank');
          }
        };
        row.appendChild(tsBtn);

        const body = document.createElement('div');
        body.className = 'vn-note-body';
        const txt = document.createElement('div');
        txt.className = 'vn-note-text';
        txt.textContent = (it.is_question ? '❓ ' : '') + (it.text || (it.image_rel ? '（截图）' : ''));
        body.appendChild(txt);

        if (it.image_url) {
          const im = document.createElement('img');
          const baseR = await getBaseUrl();
          im.src = baseR + '/' + it.image_rel;
          im.className = 'vn-note-thumb';
          body.appendChild(im);
        }
        if (it.ai_answer) {
          const a = document.createElement('div');
          a.className = 'vn-note-ai';
          a.textContent = 'AI：' + it.ai_answer;
          body.appendChild(a);
        }
        row.appendChild(body);

        const del = document.createElement('button');
        del.className = 'vn-del-btn';
        del.textContent = '删';
        del.title = '删除这条笔记块';
        del.onclick = async () => {
          if (!confirm('删除这条笔记块？（会同时从 .md 中移除这一条，不影响其它内容）')) return;
          try {
            await api('/api/delete_item', 'POST', { note_key: r.note_key, item_id: it.item_id });
            refreshDrawer();
          } catch (e) { alert('删除失败：' + e.message); }
        };
        row.appendChild(del);
        list.appendChild(row);
      }
    } catch (e) {
      list.textContent = '加载失败：' + e.message;
    }
  }

  async function getBaseUrl() {
    return new Promise((resolve) => {
      chrome.runtime.sendMessage({ type: 'GET_SERVER_BASE' }, (r) => {
        resolve((r && r.serverBase) || 'http://127.0.0.1:8765');
      });
    });
  }

  // Lightweight annotation overlay (full-resolution canvas)
  function openAnnotator(sh, dataUrl, onDone) {
    const ov = document.createElement('div');
    ov.className = 'vn-ann-ov';
    ov.style.pointerEvents = 'auto';
    ov.innerHTML = `
      <div class="vn-ann-bar">
        <button data-tool="pen">画笔(1)</button>
        <button data-tool="arrow">箭头(2)</button>
        <button data-tool="rect">方框(3)</button>
        <button data-tool="text">文字(4)</button>
        <span class="vn-ann-colors"></span>
        <button class="undo">撤销</button>
        <button class="ok primary">完成插入 (Enter)</button>
        <button class="cancel">取消 (Esc)</button>
      </div>
      <canvas class="vn-ann-canvas"></canvas>`;
    sh.appendChild(ov);

    const c = ov.querySelector('canvas');
    const ctx = c.getContext('2d');
    let tool = 'pen', color = '#ff3b30', history = [], drawing = false, start = null, snap = null;
    const img = new Image();
    img.onload = () => {
      c.width = img.naturalWidth; c.height = img.naturalHeight;
      ctx.drawImage(img, 0, 0);
      pushH();
    };
    img.src = dataUrl;

    function pushH() { history.push(ctx.getImageData(0, 0, c.width, c.height)); if (history.length > 30) history.shift(); }
    const refreshBtns = () => ov.querySelectorAll('[data-tool]').forEach(b => b.style.background = b.dataset.tool === tool ? '#3d74ff' : '#232a3d');
    refreshBtns();
    ov.querySelectorAll('[data-tool]').forEach(b => b.onclick = () => { tool = b.dataset.tool; refreshBtns(); });
    ['#ff3b30', '#ffcc00', '#34c759', '#0a84ff', '#ffffff'].forEach(cc => {
      const d = document.createElement('span');
      d.className = 'vn-color-dot';
      d.style.background = cc;
      d.onclick = () => { color = cc; };
      ov.querySelector('.vn-ann-colors').appendChild(d);
    });
    ov.querySelector('.undo').onclick = () => { if (history.length > 1) { history.pop(); ctx.putImageData(history[history.length - 1], 0, 0); } };
    const closeAnn = () => { document.removeEventListener('keydown', keyH, true); ov.remove(); };
    ov.querySelector('.cancel').onclick = closeAnn;
    ov.querySelector('.ok').onclick = () => { const out = c.toDataURL('image/jpeg', 0.92); closeAnn(); onDone(out); };

    const pt = (e) => { const r = c.getBoundingClientRect(); return { x: (e.clientX - r.left) * c.width / r.width, y: (e.clientY - r.top) * c.height / r.height }; };
    function shape(a, b, t) {
      ctx.strokeStyle = color; ctx.fillStyle = color; ctx.lineWidth = Math.max(4, c.width / 350); ctx.lineCap = 'round';
      if (t === 'pen') { ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke(); }
      else if (t === 'rect') ctx.strokeRect(a.x, a.y, b.x - a.x, b.y - a.y);
      else if (t === 'arrow') {
        const ang = Math.atan2(b.y - a.y, b.x - a.x);
        const hd = Math.hypot(b.x - a.x, b.y - a.y) * 0.2 + 16;
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(b.x, b.y);
        ctx.lineTo(b.x - hd * Math.cos(ang - 0.45), b.y - hd * Math.sin(ang - 0.45));
        ctx.lineTo(b.x - hd * Math.cos(ang + 0.45), b.y - hd * Math.sin(ang + 0.45));
        ctx.closePath(); ctx.fill();
      }
    }
    c.onpointerdown = (e) => {
      if (e.button !== 0) return;
      const p = pt(e);
      if (tool === 'text') {
        const txt = prompt('输入标注文字：');
        if (txt) {
          ctx.font = `bold ${Math.round(c.width / 30)}px sans-serif`;
          ctx.lineWidth = 6; ctx.strokeStyle = '#000'; ctx.strokeText(txt, p.x, p.y);
          ctx.fillStyle = color; ctx.fillText(txt, p.x, p.y);
          pushH();
        }
        return;
      }
      drawing = true; start = p; snap = ctx.getImageData(0, 0, c.width, c.height);
      c.setPointerCapture(e.pointerId);
    };
    c.onpointermove = (e) => {
      if (!drawing) return;
      const p = pt(e);
      if (tool === 'pen') { shape(start, p, 'pen'); start = p; }
      else { ctx.putImageData(snap, 0, 0); shape(start, p, tool); }
    };
    c.onpointerup = () => { if (drawing) { drawing = false; pushH(); } };

    function keyH(e) {
      if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); closeAnn(); }
      else if (e.key === 'Enter' && e.target.tagName !== 'BUTTON') { e.preventDefault(); e.stopImmediatePropagation(); const out = c.toDataURL('image/jpeg', 0.92); closeAnn(); onDone(out); }
      else if (['1', '2', '3', '4'].includes(e.key) && !e.altKey && !e.ctrlKey) {
        e.preventDefault(); e.stopImmediatePropagation();
        tool = ({ '1': 'pen', '2': 'arrow', '3': 'rect', '4': 'text' })[e.key]; refreshBtns();
      }
    }
    document.addEventListener('keydown', keyH, true);
  }

  chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
    if (msg && msg.type === 'VN_TRIGGER') {
      handleTrigger(msg.action);
      sendResponse({ ok: true });
    } else if (msg && msg.type === 'VN_PING') {
      sendResponse({ ok: true });
    }
  });

  // Fallback local hotkey listener (deduplicated with backend global hotkeys)
  function matchHotkey(e, spec) {
    if (!spec) return false;
    const parts = spec.split('+').map(s => s.trim().toLowerCase()).filter(Boolean);
    const needCtrl = parts.includes('ctrl') || parts.includes('control');
    const needAlt = parts.includes('alt');
    const needShift = parts.includes('shift');
    const needMeta = parts.some(p => ['win', 'cmd', 'meta', 'super'].includes(p));
    const key = parts.find(p => !['ctrl', 'control', 'alt', 'shift', 'win', 'cmd', 'meta', 'super'].includes(p));
    if (!key) return false;
    const k = e.key.toLowerCase() === ' ' ? 'space' : (e.key.toLowerCase() === 'escape' ? 'esc' : e.key.toLowerCase());
    return e.ctrlKey === needCtrl && e.altKey === needAlt && e.shiftKey === needShift && e.metaKey === needMeta && k === key;
  }

  window.addEventListener('keydown', (e) => {
    if (!hotkeysCache || popupState) return;
    for (const act of ['screenshot', 'note', 'question', 'panel']) {
      if (matchHotkey(e, hotkeysCache[act])) {
        e.preventDefault();
        handleTrigger(act);
        break;
      }
    }
  }, true);

  async function loadHotkeys() {
    try {
      const r = await api('/api/hotkeys');
      if (r && r.hotkeys) hotkeysCache = r.hotkeys;
      if (r && r.web_single_pack_mode) webSinglePackMode = r.web_single_pack_mode;
    } catch (e) {}
  }
  loadHotkeys();
  setInterval(loadHotkeys, 10000);

  const CSS_TEXT = `
    .vn-popup, .vn-drawer {
      position: fixed; top: 72px; width: 380px; background: #1d212e; color: #e8ecf5;
      border: 1px solid #3a4260; border-radius: 10px; box-shadow: 0 12px 40px rgba(0,0,0,0.55);
      font-family: "Microsoft YaHei UI", system-ui, sans-serif; font-size: 13px; z-index: 2147483647;
      overflow: hidden; pointer-events: auto;
    }
    .vn-drawer { right: 24px; left: auto !important; width: 360px; max-height: 78vh; display: flex; flex-direction: column; }
    .vn-hdr { background: #282d3d; padding: 9px 12px; display: flex; justify-content: space-between; align-items: center; cursor: move; user-select: none; }
    .vn-title { font-weight: 600; font-size: 13px; }
    .vn-close { cursor: pointer; color: #9aa4bf; font-size: 18px; line-height: 1; padding: 0 4px; }
    .vn-close:hover { color: #fff; }
    .vn-body { padding: 10px 12px 12px; }
    .vn-trow { display: flex; align-items: center; gap: 5px; margin-bottom: 8px; }
    .vn-tinput { width: 76px; background: #131620; border: 1px solid #323a52; color: #e8ecf5; padding: 4px 6px; border-radius: 5px; font-family: Consolas, monospace; }
    .vn-tbtn, .vn-brow button { background: #282d3d; color: #e8ecf5; border: 1px solid #343c54; padding: 4px 9px; border-radius: 5px; cursor: pointer; font-size: 12px; }
    .vn-brow button:disabled { opacity: 0.5; cursor: default; }
    .vn-status { margin-left: auto; font-size: 11px; color: #9aa4bf; }
    .vn-thumb { width: 100%; max-height: 190px; object-fit: contain; background: #000; border-radius: 6px; margin-bottom: 6px; display: block; }
    .vn-brow { display: flex; gap: 6px; margin-bottom: 8px; align-items: center; }
    .vn-text { width: 100%; box-sizing: border-box; background: #131620; border: 1px solid #323a52; color: #e8ecf5; border-radius: 6px; padding: 8px; font-family: "Microsoft YaHei UI", sans-serif; font-size: 13px; resize: vertical; outline: none; margin-bottom: 8px; }
    .vn-text:focus { border-color: #3d74ff; }
    .main-btns { margin-bottom: 0; }
    .vn-brow button.primary, button.primary { background: #3d74ff !important; border-color: #3d74ff !important; color: #fff !important; }
    .vn-brow button.accent { background: #6d4aff !important; border-color: #6d4aff !important; color: #fff !important; }
    .vn-brow button.ghost { background: transparent !important; margin-left: auto; }
    .vn-ai-wrap { margin-bottom: 10px; }
    .vn-ai { background: #141b2b; color: #cde0ff; border-radius: 6px; padding: 9px 10px; max-height: 260px; overflow-y: auto; white-space: pre-wrap; line-height: 1.65; font-size: 13px; }
    .vn-toast { position: fixed; right: 28px; bottom: 64px; background: #1f2c24; color: #6ee7a0; border: 1px solid #3d7a52; padding: 8px 16px; border-radius: 8px; font-size: 13px; font-family: "Microsoft YaHei UI", sans-serif; box-shadow: 0 6px 20px rgba(0,0,0,0.4); z-index: 2147483647; }
    .vn-toast.err { background: #2e1d1d; color: #ff8a80; border-color: #7a3d3d; }
    .vn-drawer-list { overflow-y: auto; padding: 8px 10px; }
    .vn-empty { color: #8e99b5; padding: 16px; text-align: center; }
    .vn-note-row { display: flex; align-items: flex-start; gap: 8px; background: #242a3a; padding: 8px 10px; border-radius: 7px; margin-bottom: 8px; }
    .vn-ts-btn { background: #243254; color: #8ab4ff; border: 0; border-radius: 5px; padding: 3px 8px; cursor: pointer; font-family: Consolas, monospace; white-space: nowrap; flex-shrink: 0; }
    .vn-note-body { flex: 1; min-width: 0; }
    .vn-note-text { line-height: 1.5; word-break: break-word; }
    .vn-note-thumb { width: 100%; max-height: 120px; object-fit: contain; background: #000; margin-top: 6px; border-radius: 4px; }
    .vn-note-ai { color: #a9c7ff; background: #182238; border-radius: 5px; padding: 5px 7px; margin-top: 6px; font-size: 12px; white-space: pre-wrap; max-height: 140px; overflow-y: auto; }
    .vn-del-btn { background: transparent; color: #8e99b5; border: 0; cursor: pointer; font-size: 12px; }
    .vn-del-btn:hover { color: #ff7b72; }
    .vn-ann-ov { position: fixed; inset: 0; background: rgba(8,10,16,0.94); display: flex; flex-direction: column; align-items: center; justify-content: center; z-index: 2147483647; }
    .vn-ann-bar { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; font-family: "Microsoft YaHei UI", sans-serif; flex-wrap: wrap; justify-content: center; }
    .vn-ann-bar button { background: #232a3d; color: #eee; border: 1px solid #3d4660; padding: 7px 13px; border-radius: 6px; cursor: pointer; }
    .vn-ann-bar button.primary { background: #3d74ff; }
    .vn-color-dot { display: inline-block; width: 20px; height: 20px; border-radius: 50%; cursor: pointer; border: 2px solid #666; }
    .vn-ann-canvas { max-width: 92vw; max-height: 78vh; cursor: crosshair; background: #000; box-shadow: 0 8px 30px rgba(0,0,0,0.6); }
  `;
})();
