/* Monobot Main Controller — Instant Optimistic UX + Split Canvas + Subagents + Scheduler */

import { api, connectStream } from './api.js';
import { avatarHtml } from './avatar.js';
import { icon } from './icons.js';
import {
  renderArtifactsPopover,
  renderCatalogCards,
  renderCommandPalette,
  renderComposioGuideModal,
  renderComposerPermsButton,
  renderComposerPermsMenu,
  renderCreateModal,
  renderEmailDraftModal,
  renderFileTray,
  renderInspector,
  renderMessages,
  renderOnboardingModal,
  renderPairModal,
  renderSettingsShell,
  renderSidebar,
  renderSplitCanvas,
} from './render.js';

const $ = (s) => document.querySelector(s);

let state = null;
let messages = [];
let activeRoom = { type: 'bot', id: 'bot_chief' };
let searchQuery = '';
let choiceSelections = new Map();
let proposalPermEdits = new Map();
let pendingFiles = [];
let createDraft = { color: '#8b5cf6', shape: 'cloud' };
let stopStream = null;
let sseTimer = null;
let cachedMuseInfo = null;
let cachedMarket = null;
let cachedCatalog = null;
let catalogCat = 'All';
let catalogQuery = '';
let pendingOAuthSync = false;
let cachedSessions = [];
let marketPreview = null;
let onboardStep = 1;
let inspectorTab = 'activity';
let splitItem = null;
let setupRequired = false;
let recognition = null;
let selectedQuoteText = '';

function toast(msg) {
  const el = $('#toast');
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(el._t);
  el._t = setTimeout(() => { el.hidden = true; }, 2600);
}

function applyTheme(theme) {
  try { localStorage.setItem('monobot_theme', theme || 'light'); } catch (e) {}
  const resolved = theme === 'system'
    ? (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')
    : theme;
  document.documentElement.setAttribute('data-theme', resolved);
  $('#metaTheme').setAttribute('content', resolved === 'dark' ? '#0d0d0f' : '#ffffff');
}

function openModal(html, wide = false) {
  const dlg = $('#modal');
  dlg.classList.toggle('modal-wide', wide);
  $('#modalContent').innerHTML = html;
  if (!dlg.open) dlg.showModal();
}

function closeModal() {
  const dlg = $('#modal');
  if (dlg.open) dlg.close();
}

function openSplitCanvas(item) {
  splitItem = item;
  const sc = $('#splitCanvas');
  sc.innerHTML = renderSplitCanvas(item);
  sc.hidden = false;
  $('#inspector').hidden = true;
  if (window.innerWidth > 820) {
    $('#sidebar').classList.add('collapsed');
  }
}

function closeSplitCanvas() {
  splitItem = null;
  $('#splitCanvas').hidden = true;
  $('#splitCanvas').innerHTML = '';
}

function activeEntity() {
  if (!state) return null;
  if (activeRoom.type === 'bot') return state.bots.find((b) => b.id === activeRoom.id) || state.bots[0] || null;
  return state.teams.find((t) => t.id === activeRoom.id) || state.bots[0] || null;
}

function drawFileTray() {
  const tray = $('#fileTray');
  tray.hidden = pendingFiles.length === 0;
  tray.innerHTML = renderFileTray(pendingFiles);
}

function drawWorkspace() {
  if (!state) return;
  applyTheme(state.settings.theme || 'light');

  const { pinnedHtml, sectionsHtml } = renderSidebar(state, activeRoom, searchQuery);
  $('#pinnedArea').innerHTML = pinnedHtml;
  $('#sectionsArea').innerHTML = sectionsHtml;

  const dot = $('#museStatusDot');
  dot.classList.toggle('online', Boolean(state.muse.connected));
  dot.title = state.muse.connected ? 'Muse Live' : 'Local mode';

  const ent = activeEntity();
  if (ent) {
    $('.stage').style.setProperty('--chat-tone', ent.color || '#111111');
    $('#headerAvatar').innerHTML = activeRoom.type === 'bot'
      ? avatarHtml(ent, 24, Boolean(ent.is_starred))
      : avatarHtml({ id: ent.id, color: ent.color, shape: 'flower' }, 24, false);
    $('#headerName').textContent = ent.name;
    $('#composerInput').placeholder = splitItem
      ? `Message about "${splitItem.filename || splitItem.title}"`
      : `Message ${ent.name}`;

    const working = activeRoom.type === 'bot' && ent.status === 'working';
    $('#workingLine').hidden = !working;
    if (working) {
      $('#workingAvatar').innerHTML = avatarHtml(ent, 18, false);
      const stTxt = ent.status_text || 'Working...';
      const pollAge = state.muse?.poll_age_seconds;
      const museOnline = pollAge !== null && pollAge !== undefined && pollAge <= 60;
      const safetyNet = pollAge !== null && pollAge !== undefined && pollAge <= 150;
      const elapsedSec = ent.updated_at ? Math.max(0, Math.floor((Date.now() - Date.parse(ent.updated_at)) / 1000)) : 0;
      if (stTxt.startsWith('Muse is thinking') || stTxt.startsWith('Delegating')) {
        $('#workingText').textContent = elapsedSec >= 3 ? `${stTxt} (${elapsedSec}s)` : stTxt;
      } else if (stTxt === 'Waiting for Muse...') {
        $('#workingText').textContent = museOnline
          ? `Queued · Muse online (picking up${elapsedSec >= 3 ? ` · ${elapsedSec}s` : '...'})`
          : safetyNet
            ? `Queued · Muse safety net active (≤1m${elapsedSec >= 3 ? ` · ${elapsedSec}s` : ''})`
            : 'Muse is asleep (runtime pause) — open muse.ai and send any message to wake it';
      } else {
        $('#workingText').textContent = stTxt;
      }
    }
  }

  const permsBtn = $('#btnComposerPerms');
  if (permsBtn) {
    const isAllow = state.settings?.chat_permission_mode === 'allow';
    permsBtn.classList.toggle('is-allow', isAllow);
    permsBtn.innerHTML = renderComposerPermsButton(state);
  }
  const permsMenu = $('#composerPermsMenu');
  if (permsMenu && !permsMenu.hidden) {
    permsMenu.innerHTML = renderComposerPermsMenu(state);
  }

  const artBtn = $('#btnHeaderArtifacts');
  const artPop = $('#artifactsPopover');
  if (artBtn) {
    const roomArts = (state.artifacts || []).filter(
      (a) => a.room_type === activeRoom.type && a.room_id === activeRoom.id
    );
    const totalArts = roomArts.length || (state.artifacts || []).length;
    artBtn.hidden = totalArts === 0;
    const cntEl = $('#headerArtCount');
    if (cntEl) cntEl.textContent = String(totalArts);
    if (artPop && !artPop.hidden) {
      artPop.innerHTML = renderArtifactsPopover(state, activeRoom, false);
    }
  }

  $('#chatStream').innerHTML = renderMessages(messages, state, activeRoom);

  if (!$('#inspector').hidden && activeRoom.type === 'bot') {
    $('#inspector').innerHTML = renderInspector(ent, state, inspectorTab);
  }
}

function scrollToBottom() {
  const sc = $('#chatScroll');
  sc.scrollTop = sc.scrollHeight;
}

async function refreshState(reloadMessages = false) {
  state = await api('/api/state');
  const ent = activeEntity();
  if (ent) {
    activeRoom = {
      type: state.bots.some((b) => b.id === ent.id) ? 'bot' : 'team',
      id: ent.id,
    };
  }
  if (reloadMessages) {
    const data = await api(`/api/rooms/${activeRoom.type}/${activeRoom.id}/messages`);
    messages = data.messages || [];
  }
  drawWorkspace();
}

async function openRoom(type, id) {
  activeRoom = { type, id };
  $('#sidebar').classList.remove('mobile-open');
  $('#mobileBackdrop').hidden = true;
  const data = await api(`/api/rooms/${type}/${id}/messages`);
  messages = data.messages || [];
  drawWorkspace();
  scrollToBottom();
}

async function uploadFiles(fileList) {
  for (const file of fileList) {
    if (pendingFiles.length >= 6) {
      toast('Max 6 files per message');
      break;
    }
    if (!file.size || file.size > 25 * 1024 * 1024) {
      toast(`Skipped ${file.name} (must be 1B–25MB)`);
      continue;
    }
    const isImg = file.type.startsWith('image/') || /\.(png|jpe?g|gif|webp|avif)$/i.test(file.name || '');
    const isVid = file.type.startsWith('video/') || /\.(mp4|webm|mov|m4v)$/i.test(file.name || '');
    const previewUrl = (isImg || isVid) ? URL.createObjectURL(file) : null;
    const tempId = `tmp_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
    const entry = {
      id: tempId,
      filename: file.name,
      mime: file.type || 'application/octet-stream',
      size: file.size,
      previewUrl,
      isVideo: isVid,
      isImage: isImg,
      uploading: true,
    };
    pendingFiles.push(entry);
    drawFileTray();

    const fd = new FormData();
    fd.append('file', file);
    fd.append('room_type', activeRoom.type);
    fd.append('room_id', activeRoom.id);
    try {
      const res = await fetch('/api/files', { method: 'POST', credentials: 'same-origin', body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || data.detail || `Upload failed (${res.status})`);
      Object.assign(entry, data, { uploading: false });
      drawFileTray();
    } catch (err) {
      const idx = pendingFiles.indexOf(entry);
      if (idx >= 0) pendingFiles.splice(idx, 1);
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      drawFileTray();
      toast(err.message || 'Upload failed');
    }
  }
}

async function sendCurrentMessage() {
  const input = $('#composerInput');
  const text = input.value.trim();
  if (!text && !pendingFiles.length) return;
  const attachmentIds = pendingFiles.map((f) => f.id);
  const optimisticAttachments = [...pendingFiles];
  input.value = '';
  input.style.height = 'auto';
  $('#mentionPopup').hidden = true;
  $('#composerMenu').hidden = true;

  // Instant optimistic render (0ms perceived latency)
  messages.push({
    id: `opt_${Date.now()}`,
    room_type: activeRoom.type,
    room_id: activeRoom.id,
    sender_role: 'user',
    sender_bot_id: null,
    kind: 'text',
    body: text || `Attached ${optimisticAttachments.length} file(s)`,
    meta: { attachments: optimisticAttachments },
    reactions: [],
    created_at: new Date().toISOString(),
  });
  drawWorkspace();
  scrollToBottom();

  try {
    await api(`/api/rooms/${activeRoom.type}/${activeRoom.id}/messages`, {
      method: 'POST',
      body: { text, attachment_ids: attachmentIds },
    });
    for (const f of pendingFiles) if (f.previewUrl) URL.revokeObjectURL(f.previewUrl);
    pendingFiles = [];
    drawFileTray();
    await refreshState(true);
    scrollToBottom();
  } catch (err) {
    toast(err.message || 'Failed to send');
  }
}

async function openSettings(tab = 'general') {
  if (tab === 'muse') {
    try { cachedMuseInfo = await api('/api/muse/setup'); } catch { cachedMuseInfo = null; }
  }
  if (tab === 'marketplace' && !cachedMarket) {
    try { cachedMarket = await api('/api/marketplace/templates'); } catch { cachedMarket = { curated: [], live: [] }; }
  }
  if (tab === 'connectors') {
    try {
      cachedCatalog = await api(`/api/oauth/catalog?q=${encodeURIComponent(catalogQuery)}&category=${encodeURIComponent(catalogCat)}`);
    } catch { cachedCatalog = { items: [], total: 0 }; }
  }
  if (tab === 'general') {
    try { cachedSessions = (await api('/api/auth/sessions')).sessions || []; } catch { cachedSessions = []; }
  }
  openModal(renderSettingsShell(state, tab, cachedMuseInfo, cachedMarket, marketPreview, cachedSessions, cachedCatalog, catalogCat, catalogQuery), true);
  requestAnimationFrame(() => {
    document.querySelector('.settings-nav-btn.active')?.scrollIntoView({ inline: 'nearest', block: 'nearest' });
  });
}

function toggleComposerMenu() {
  const menu = $('#composerMenu');
  if (!menu.hidden) {
    menu.hidden = true;
    return;
  }
  menu.innerHTML = `
    <button type="button" class="composer-menu-item" data-cm-action="attach"><span class="cm-ico">${icon('paperclip', 15)}</span><span>Attach photos & files</span></button>
    <button type="button" class="composer-menu-item" data-cm-action="webprice"><span class="cm-ico">${icon('globe', 15)}</span><span>Browse web & check price</span></button>
    <button type="button" class="composer-menu-item" data-cm-action="email"><span class="cm-ico">${icon('mail', 15)}</span><span>Draft email (.eml)</span></button>
    <button type="button" class="composer-menu-item" data-cm-action="marketplace"><span class="cm-ico">${icon('store', 15)}</span><span>Import from Grok Marketplace</span></button>
    <button type="button" class="composer-menu-item" data-cm-action="subagent"><span class="cm-ico">${icon('cpu', 15)}</span><span>Spawn temporary subagent</span></button>
    <button type="button" class="composer-menu-item" data-cm-action="plan"><span class="cm-ico">${icon('file', 15)}</span><span>Draft a markdown plan</span></button>
    <button type="button" class="composer-menu-item" data-cm-action="connectors"><span class="cm-ico">${icon('plug', 15)}</span><span>Check connected accounts</span></button>
  `;
  menu.hidden = false;
}

function showContextMenu(x, y, type, id) {
  const menu = $('#contextMenu');
  if (type !== 'bot') {
    menu.innerHTML = `<button class="context-item" data-open-type="team" data-open-id="${id}">Open Team</button>`;
  } else {
    const bot = state.bots.find((b) => b.id === id);
    if (!bot) return;
    menu.innerHTML = `
      <button class="context-item" data-ctx-pin="${bot.id}" data-val="${bot.is_pinned ? '0' : '1'}">${icon('pin', 14)}<span>${bot.is_pinned ? 'Unpin' : 'Pin to top'}</span></button>
      <button class="context-item" data-ctx-unread="${bot.id}">${icon('bellOff', 14)}<span>Mark as Unread</span></button>
      <button class="context-item" data-ctx-rename="${bot.id}">${icon('pencil', 14)}<span>Rename Bot</span></button>
      <button class="context-item" data-ctx-inspect="${bot.id}">${icon('settings', 14)}<span>Inspect & Customize</span></button>
      <button class="context-item danger" data-ctx-archive="${bot.id}">${icon('archive', 14)}<span>Archive</span></button>
    `;
  }
  menu.hidden = false;
  menu.style.left = `${Math.min(x, window.innerWidth - 205)}px`;
  menu.style.top = `${Math.min(y, window.innerHeight - 220)}px`;
}

function hideContextMenu() {
  $('#contextMenu').hidden = true;
}

function updateMentionPopup() {
  const input = $('#composerInput');
  const match = input.value.match(/@([a-zA-Z0-9_-]*)$/);
  const pop = $('#mentionPopup');
  if (!match || !state) {
    pop.hidden = true;
    return;
  }
  const q = match[1].toLowerCase();
  const hits = state.bots.filter((b) => b.name.toLowerCase().includes(q));
  if (!hits.length) {
    pop.hidden = true;
    return;
  }
  pop.innerHTML = hits
    .slice(0, 6)
    .map(
      (b) => `<button type="button" class="mention-item" data-mention-name="${b.name.replaceAll('"', '')}">
        ${avatarHtml(b, 22, false)}<span>${b.name}</span>
      </button>`
    )
    .join('');
  pop.hidden = false;
}

function toggleDictation() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    toast('Speech dictation not supported in this browser');
    return;
  }
  const btn = $('#btnMic');
  if (recognition) {
    recognition.stop();
    recognition = null;
    btn.classList.remove('recording');
    return;
  }
  recognition = new SR();
  recognition.lang = state?.settings?.language === 'es' ? 'es-ES' : 'en-US';
  recognition.interimResults = false;
  recognition.onresult = (ev) => {
    const t = ev.results?.[0]?.[0]?.transcript || '';
    const input = $('#composerInput');
    input.value = (input.value ? `${input.value} ` : '') + t;
  };
  recognition.onend = () => {
    recognition = null;
    btn.classList.remove('recording');
  };
  recognition.start();
  btn.classList.add('recording');
}

async function bootApp() {
  $('#gate').hidden = true;
  $('#app').hidden = false;
  await refreshState(true);
  scrollToBottom();
  if (stopStream) stopStream();
  stopStream = connectStream(() => {
    clearTimeout(sseTimer);
    sseTimer = setTimeout(() => {
      refreshState(true).catch(() => {});
    }, 120);
  });
  if (!state.settings.onboarding_completed) {
    try { cachedMuseInfo = await api('/api/muse/setup'); } catch { cachedMuseInfo = null; }
    onboardStep = 1;
    openModal(renderOnboardingModal(state, onboardStep), false);
  }
}

async function init() {
  $('#gateLogo').innerHTML = avatarHtml({ id: 'bot_chief', color: '#111111', shape: 'circle' }, 64, true);

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  }

  const params = new URLSearchParams(window.location.search);
  const pairCode = params.get('pair');
  if (pairCode) {
    try {
      await api('/api/login', { method: 'POST', body: { key: pairCode } });
      window.history.replaceState({}, '', '/');
      await bootApp();
      return;
    } catch {
      $('#loginKey').value = pairCode;
    }
  }

  const auth = await api('/api/auth/status');
  setupRequired = Boolean(auth.setup_required);
  if (auth.authenticated) {
    await bootApp();
  } else {
    if (setupRequired) {
      $('#gateTitle').textContent = 'Create your password';
      $('#gateSub').textContent = 'One simple password protects your Monobot workspace.';
      $('#loginKey').placeholder = 'Choose a password (6+ chars)';
      $('#loginKey').autocomplete = 'new-password';
      $('#loginConfirm').hidden = false;
      $('#gateBtn').textContent = 'Create & Start';
      $('#gateHint').textContent = 'You can pair your phone later from Settings → Pair Phone.';
    }
    $('#gate').hidden = false;
  }
}

// --- Event Listeners ---
$('#loginForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  $('#gateError').hidden = true;
  const val = $('#loginKey').value;
  try {
    if (setupRequired) {
      const confirm = $('#loginConfirm').value;
      if (val.length < 6) throw new Error('Password must be at least 6 characters');
      if (val !== confirm) throw new Error('Passwords do not match');
      await api('/api/auth/setup', { method: 'POST', body: { password: val } });
      setupRequired = false;
    } else {
      await api('/api/login', { method: 'POST', body: { key: val.trim() } });
    }
    await bootApp();
  } catch (err) {
    $('#gateError').textContent = err.message || 'Sign in failed';
    $('#gateError').hidden = false;
  }
});

$('#composerForm').addEventListener('submit', (e) => {
  e.preventDefault();
  sendCurrentMessage();
});

$('#composerInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    sendCurrentMessage();
  }
});

$('#composerInput').addEventListener('input', () => {
  const el = $('#composerInput');
  el.style.height = 'auto';
  el.style.height = `${Math.min(el.scrollHeight, 150)}px`;
  updateMentionPopup();
});

$('#composerInput').addEventListener('paste', (e) => {
  const files = e.clipboardData?.files;
  if (files && files.length) {
    e.preventDefault();
    uploadFiles(files);
  }
});

const stageEl = $('.stage');
stageEl.addEventListener('dragover', (e) => {
  if (e.dataTransfer?.types?.includes('Files')) {
    e.preventDefault();
    stageEl.classList.add('drop-active');
  }
});
stageEl.addEventListener('dragleave', (e) => {
  if (e.target === stageEl) stageEl.classList.remove('drop-active');
});
stageEl.addEventListener('drop', (e) => {
  stageEl.classList.remove('drop-active');
  if (e.dataTransfer?.files?.length) {
    e.preventDefault();
    uploadFiles(e.dataTransfer.files);
  }
});

$('#filePicker').addEventListener('change', (e) => {
  if (e.target.files?.length) uploadFiles(e.target.files);
  e.target.value = '';
});

$('#btnMic').addEventListener('click', toggleDictation);
$('#btnComposerPlus').addEventListener('click', (e) => {
  e.stopPropagation();
  toggleComposerMenu();
});

$('#btnSearch').addEventListener('click', () => {
  const sb = $('#sidebar');
  if (sb.classList.contains('collapsed')) sb.classList.remove('collapsed');
  const wrap = $('#searchWrap');
  wrap.hidden = !wrap.hidden;
  if (!wrap.hidden) $('#searchInput').focus();
});

$('#searchInput').addEventListener('input', (e) => {
  searchQuery = e.target.value;
  if (!state) return;
  const { pinnedHtml, sectionsHtml } = renderSidebar(state, activeRoom, searchQuery);
  $('#pinnedArea').innerHTML = pinnedHtml;
  $('#sectionsArea').innerHTML = sectionsHtml;
});

$('#btnCollapseSide').addEventListener('click', () => {
  if (window.innerWidth <= 820) {
    $('#sidebar').classList.remove('mobile-open');
    $('#mobileBackdrop').hidden = true;
  } else {
    $('#sidebar').classList.toggle('collapsed');
  }
});

$('#btnOpenSide').addEventListener('click', () => {
  if (window.innerWidth <= 820) {
    $('#sidebar').classList.add('mobile-open');
    $('#mobileBackdrop').hidden = false;
  } else {
    $('#sidebar').classList.toggle('collapsed');
  }
});

$('#mobileBackdrop').addEventListener('click', () => {
  $('#sidebar').classList.remove('mobile-open');
  $('#mobileBackdrop').hidden = true;
});

window.addEventListener('resize', () => {
  if (window.innerWidth > 820) {
    $('#sidebar').classList.remove('mobile-open');
    $('#mobileBackdrop').hidden = true;
  }
});

$('#btnNewTop').addEventListener('click', () => {
  createDraft = { color: '#8b5cf6', shape: 'cloud' };
  openModal(renderCreateModal(state, 'bot', createDraft));
});
$('#btnSideCreate').addEventListener('click', () => {
  createDraft = { color: '#8b5cf6', shape: 'cloud' };
  openModal(renderCreateModal(state, 'bot', createDraft));
});
$('#btnApps').addEventListener('click', () => openSettings('connectors'));
$('#btnAccount').addEventListener('click', () => openSettings('general'));

$('#btnHeaderShare').addEventListener('click', async () => {
  try {
    const data = await api('/api/pair', { method: 'POST' });
    openModal(renderPairModal(data));
  } catch (err) {
    toast(err.message);
  }
});

function toggleInspector() {
  const insp = $('#inspector');
  if (activeRoom.type !== 'bot') {
    toast('Select a bot to open its inspector');
    return;
  }
  closeSplitCanvas();
  insp.hidden = !insp.hidden;
  if (!insp.hidden) insp.innerHTML = renderInspector(activeEntity(), state, inspectorTab);
}
$('#headerPill').addEventListener('click', toggleInspector);
$('#btnHeaderInfo').addEventListener('click', toggleInspector);

// Text-Selection "Add to chat ⌘L" Floating Pill
document.addEventListener('mouseup', () => {
  const sel = window.getSelection();
  const txt = (sel?.toString() || '').trim();
  const btn = $('#selectionQuote');
  if (txt.length >= 4 && (sel.anchorNode?.parentElement?.closest('.bubble') || sel.anchorNode?.parentElement?.closest('.split-canvas-body'))) {
    const rect = sel.getRangeAt(0).getBoundingClientRect();
    selectedQuoteText = txt.slice(0, 600);
    btn.style.left = `${Math.max(12, Math.min(rect.left + rect.width / 2 - 64, window.innerWidth - 160))}px`;
    btn.style.top = `${Math.max(12, rect.top - 40)}px`;
    btn.hidden = false;
  } else {
    btn.hidden = true;
  }
});

$('#selectionQuote').addEventListener('click', () => {
  if (!selectedQuoteText) return;
  const input = $('#composerInput');
  input.value = `> ${selectedQuoteText.replace(/\n/g, '\n> ')}\n\n${input.value}`;
  $('#selectionQuote').hidden = true;
  window.getSelection()?.removeAllRanges();
  input.focus();
});

document.addEventListener('contextmenu', (e) => {
  const row = e.target.closest('[data-ctx-type]');
  if (!row) return;
  e.preventDefault();
  showContextMenu(e.clientX, e.clientY, row.dataset.ctxType, row.dataset.ctxId);
});

document.addEventListener('click', async (e) => {
  if (!e.target.closest('#contextMenu')) hideContextMenu();
  if (!e.target.closest('#composerMenu') && !e.target.closest('#btnComposerPlus')) $('#composerMenu').hidden = true;
  if (!e.target.closest('.artifacts-menu-wrap')) {
    const pop = $('#artifactsPopover');
    if (pop && !pop.hidden) pop.hidden = true;
  }
  if (!e.target.closest('.composer-perms-wrap')) {
    const menu = $('#composerPermsMenu');
    if (menu && !menu.hidden) {
      menu.hidden = true;
      $('#btnComposerPerms')?.setAttribute('aria-expanded', 'false');
    }
  }

  if (e.target.closest('[data-close-modal]')) { closeModal(); return; }
  if (e.target.closest('#btnCloseInspector')) { $('#inspector').hidden = true; return; }
  if (e.target.closest('#btnCloseSplitCanvas')) { closeSplitCanvas(); drawWorkspace(); return; }

  const inspTab = e.target.closest('[data-insp-tab]');
  if (inspTab) {
    inspectorTab = inspTab.dataset.inspTab;
    $('#inspector').innerHTML = renderInspector(activeEntity(), state, inspectorTab);
    return;
  }

  const cmAct = e.target.closest('[data-cm-action]');
  if (cmAct) {
    $('#composerMenu').hidden = true;
    const act = cmAct.dataset.cmAction;
    if (act === 'attach') $('#filePicker').click();
    else if (act === 'webprice') {
      const url = window.prompt('Paste any public webpage or product URL:', 'https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html');
      if (url && url.trim()) {
        toast('Browsing & capturing live page...');
        try {
          await api('/api/tools/browse', { method: 'POST', body: { url: url.trim(), bot_id: activeRoom.type === 'bot' ? activeRoom.id : 'bot_chief' } });
          await refreshState(true);
          scrollToBottom();
        } catch (err) { toast(err.message || 'Browse failed'); }
      }
    } else if (act === 'email') openModal(renderEmailDraftModal(activeRoom.type === 'bot' ? activeRoom.id : 'bot_chief'), false);
    else if (act === 'marketplace') await openSettings('marketplace');
    else if (act === 'subagent') {
      if (activeRoom.type !== 'bot') { toast('Select a bot first'); return; }
      const task = window.prompt('What scoped task should this temporary subagent run?', 'Audit recent drafts and summarize key action items');
      if (task && task.trim()) {
        await api(`/api/bots/${activeRoom.id}/subagents`, { method: 'POST', body: { name: 'Temp Worker', task: task.trim() } });
        await refreshState(true);
        scrollToBottom();
      }
    } else if (act === 'plan') {
      $('#composerInput').value = 'Draft a markdown plan for next week';
      $('#composerInput').focus();
    } else if (act === 'connectors') await openSettings('connectors');
    return;
  }

  const editEmailBtn = e.target.closest('[data-edit-email]');
  if (editEmailBtn) {
    const mid = editEmailBtn.dataset.editEmail;
    const view = document.querySelector(`[data-email-view="${mid}"]`);
    const form = document.querySelector(`[data-email-edit="${mid}"]`);
    if (view && form) { view.hidden = true; form.hidden = false; }
    return;
  }

  const cancelEmailBtn = e.target.closest('[data-cancel-email-edit]');
  if (cancelEmailBtn) {
    const mid = cancelEmailBtn.dataset.cancelEmailEdit;
    const view = document.querySelector(`[data-email-view="${mid}"]`);
    const form = document.querySelector(`[data-email-edit="${mid}"]`);
    if (view && form) { form.hidden = true; view.hidden = false; }
    return;
  }

  const appBtn = e.target.closest('[data-approve-msg]');
  if (appBtn) {
    try {
      const res = await api(`/api/messages/${appBtn.dataset.approveMsg}/approve`, { method: 'POST', body: { decision: appBtn.dataset.decision } });
      await refreshState(true);
      scrollToBottom();
      toast(res.decision === 'approved' ? 'Approval recorded!' : 'Declined');
    } catch (err) { toast(err.message || 'Action failed'); }
    return;
  }

  const promBtn = e.target.closest('[data-promote-sub]');
  if (promBtn) {
    await api(`/api/bots/${promBtn.dataset.promoteSub}/promote`, { method: 'POST' });
    await refreshState(true);
    toast('Subagent promoted to permanent bot!');
    return;
  }

  const obStep = e.target.closest('[data-onboard-step]');
  if (obStep) {
    onboardStep = Number(obStep.dataset.onboardStep);
    if (onboardStep === 2 && !cachedMuseInfo) { try { cachedMuseInfo = await api('/api/muse/setup'); } catch {} }
    openModal(renderOnboardingModal(state, onboardStep, cachedMuseInfo), false);
    return;
  }
  if (e.target.closest('[data-finish-onboard]')) {
    await api('/api/settings', { method: 'PATCH', body: { onboarding_completed: true } });
    await refreshState(false);
    closeModal();
    return;
  }
  if (e.target.closest('[data-open-market-onboard]')) {
    await api('/api/settings', { method: 'PATCH', body: { onboarding_completed: true } });
    await refreshState(false);
    await openSettings('marketplace');
    return;
  }

  const importSlugBtn = e.target.closest('[data-import-slug]');
  if (importSlugBtn) {
    const tpl = (cachedMarket?.curated || []).find((t) => t.slug === importSlugBtn.dataset.importSlug);
    if (tpl) {
      const created = await api('/api/marketplace/import', {
        method: 'POST',
        body: { name: tpl.name, role: tpl.role, description: tpl.description, instructions: tpl.instructions, color: tpl.color, shape: tpl.shape },
      });
      closeModal();
      await refreshState(false);
      await openRoom('bot', created.id);
      toast(`Imported ${tpl.name}!`);
    }
    return;
  }

  if (e.target.closest('#btnConfirmMarketImport') && marketPreview) {
    const created = await api('/api/marketplace/import', {
      method: 'POST',
      body: { name: marketPreview.name, role: marketPreview.role, description: marketPreview.description, instructions: marketPreview.instructions, color: marketPreview.color, shape: marketPreview.shape },
    });
    const nm = marketPreview.name;
    marketPreview = null;
    closeModal();
    await refreshState(false);
    await openRoom('bot', created.id);
    toast(`Imported ${nm}!`);
    return;
  }
  if (e.target.closest('#btnCancelMarketPreview')) { marketPreview = null; await openSettings('marketplace'); return; }

  const autoBtn = e.target.closest('[data-set-autonomy]');
  if (autoBtn) {
    await api('/api/settings', { method: 'PATCH', body: { autonomy_mode: autoBtn.dataset.setAutonomy } });
    await refreshState(false);
    await openSettings('limits');
    toast(`Autonomy set to ${autoBtn.dataset.setAutonomy}`);
    return;
  }

  const rmFile = e.target.closest('[data-remove-file]');
  if (rmFile) {
    const idx = pendingFiles.findIndex((f) => f.id === rmFile.dataset.removeFile);
    if (idx >= 0) {
      if (pendingFiles[idx].previewUrl) URL.revokeObjectURL(pendingFiles[idx].previewUrl);
      pendingFiles.splice(idx, 1);
      drawFileTray();
    }
    return;
  }

  const openRoomBtn = e.target.closest('[data-open-type]');
  if (openRoomBtn) {
    try {
      await openRoom(openRoomBtn.dataset.openType, openRoomBtn.dataset.openId);
    } catch (err) {
      toast(err.message || 'Could not open chat');
    }
    return;
  }

  const secBtn = e.target.closest('[data-toggle-section]');
  if (secBtn) {
    const sec = state.sections.find((s) => s.id === secBtn.dataset.toggleSection);
    if (sec) {
      const nextCollapsed = !sec.collapsed;
      sec.collapsed = nextCollapsed;
      drawWorkspace();
      try {
        await api(`/api/sections/${sec.id}`, { method: 'PATCH', body: { collapsed: nextCollapsed } });
        await refreshState(false);
      } catch (err) {
        sec.collapsed = !nextCollapsed;
        drawWorkspace();
        toast(err.message || 'Could not update section');
      }
    }
    return;
  }

  const mentionBtn = e.target.closest('[data-mention-name]');
  if (mentionBtn) {
    const input = $('#composerInput');
    input.value = input.value.replace(/@[a-zA-Z0-9_-]*$/, `@${mentionBtn.dataset.mentionName} `);
    $('#mentionPopup').hidden = true;
    input.focus();
    return;
  }

  const chOpt = e.target.closest('[data-choice-msg]');
  if (chOpt && !chOpt.disabled) {
    const mid = chOpt.dataset.choiceMsg;
    const key = chOpt.dataset.choiceKey;
    const multi = chOpt.dataset.choiceMulti === '1';
    let set = choiceSelections.get(mid) || new Set();
    if (multi) { if (set.has(key)) set.delete(key); else set.add(key); } else set = new Set([key]);
    choiceSelections.set(mid, set);
    document.querySelectorAll(`[data-choice-msg="${mid}"]`).forEach((b) => b.classList.toggle('selected', set.has(b.dataset.choiceKey)));
    return;
  }

  const chSub = e.target.closest('[data-choice-submit]');
  if (chSub) {
    const mid = chSub.dataset.choiceSubmit;
    const sel = Array.from(choiceSelections.get(mid) || []);
    const customEl = document.querySelector(`[data-choice-custom="${mid}"]`);
    try {
      await api(`/api/messages/${mid}/choice`, { method: 'POST', body: { selected: sel, custom_text: customEl ? customEl.value.trim() : '' } });
      await refreshState(true);
      scrollToBottom();
    } catch (err) { toast(err.message); }
    return;
  }

  const connBtn = e.target.closest('[data-open-connector]');
  if (connBtn) {
    const cid = connBtn.dataset.openConnector;
    if (cid === 'muse') await openSettings('muse');
    else if (cid === 'ssh') await openSettings('ssh');
    else await openSettings('connectors');
    return;
  }

  // Open artifact OR media in Right-Side Split Canvas!
  const artBtn = e.target.closest('[data-open-artifact]');
  if (artBtn) {
    if ($('#artifactsPopover')) $('#artifactsPopover').hidden = true;
    try {
      const art = await api(`/api/artifacts/${artBtn.dataset.openArtifact}`);
      closeModal();
      openSplitCanvas({ kind: 'artifact', ...art });
      drawWorkspace();
    } catch (err) {
      toast(err.message || 'Could not open artifact');
    }
    return;
  }

  const mediaBtn = e.target.closest('[data-open-media]');
  if (mediaBtn) {
    closeModal();
    openSplitCanvas({
      kind: 'media',
      id: mediaBtn.dataset.openMedia,
      url: mediaBtn.dataset.mediaUrl,
      filename: mediaBtn.dataset.mediaName,
      mime: mediaBtn.dataset.mediaMime,
    });
    drawWorkspace();
    return;
  }

  const reactBtn = e.target.closest('[data-react-msg]');
  if (reactBtn) {
    await api(`/api/messages/${reactBtn.dataset.reactMsg}/react`, { method: 'POST', body: { emoji: reactBtn.dataset.reactEmoji } });
    await refreshState(true);
    return;
  }

  const copyBtn = e.target.closest('[data-copy-text]');
  if (copyBtn) {
    try { await navigator.clipboard.writeText(copyBtn.dataset.copyText); toast('Copied!'); } catch { toast('Copy failed'); }
    return;
  }

  const speakBtn = e.target.closest('[data-speak-text]');
  if (speakBtn && window.speechSynthesis) {
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(new SpeechSynthesisUtterance(speakBtn.dataset.speakText.slice(0, 600)));
    return;
  }

  const colBtn = e.target.closest('[data-pick-color]');
  if (colBtn) {
    const bid = colBtn.dataset.botId;
    if (bid) { await api(`/api/bots/${bid}`, { method: 'PATCH', body: { color: colBtn.dataset.pickColor } }); await refreshState(false); }
    else { createDraft.color = colBtn.dataset.pickColor; openModal(renderCreateModal(state, 'bot', createDraft)); }
    return;
  }

  const shpBtn = e.target.closest('[data-pick-shape]');
  if (shpBtn) {
    const bid = shpBtn.dataset.botId;
    if (bid) { await api(`/api/bots/${bid}`, { method: 'PATCH', body: { shape: shpBtn.dataset.pickShape } }); await refreshState(false); }
    else { createDraft.shape = shpBtn.dataset.pickShape; openModal(renderCreateModal(state, 'bot', createDraft)); }
    return;
  }

  const rtnBtn = e.target.closest('[data-toggle-routine]');
  if (rtnBtn) {
    await api(`/api/routines/${rtnBtn.dataset.toggleRoutine}`, { method: 'PATCH', body: { active: rtnBtn.dataset.routineActive === '1' } });
    await refreshState(false);
    return;
  }

  const runRtn = e.target.closest('[data-run-routine]');
  if (runRtn) {
    await api(`/api/routines/${runRtn.dataset.runRoutine}/run`, { method: 'POST' });
    await refreshState(true);
    scrollToBottom();
    toast('Routine executed!');
    return;
  }

  const delRtn = e.target.closest('[data-delete-routine]');
  if (delRtn) {
    await api(`/api/routines/${delRtn.dataset.deleteRoutine}`, { method: 'DELETE' });
    await refreshState(false);
    toast('Routine removed');
    return;
  }

  if (e.target.closest('#btnPresetMorning')) {
    const form = $('#addRoutineForm');
    if (form) {
      form.querySelector('[name="title"]').value = 'Daily 08:00 Summary';
      form.querySelector('[name="prompt"]').value = 'Check my latest Gmail & today Google Calendar events and send an executive morning brief aligned with my goal.';
      form.querySelector('[name="interval_type"]').value = 'daily';
      form.querySelector('[name="schedule_time"]').value = '08:00';
      form.querySelector('[name="title"]').focus();
    }
    return;
  }

  const createTab = e.target.closest('[data-create-tab]');
  if (createTab) { openModal(renderCreateModal(state, createTab.dataset.createTab, createDraft)); return; }

  const appsTab = e.target.closest('[data-apps-tab]');
  if (appsTab) { await openSettings(appsTab.dataset.appsTab); return; }

  if (e.target.closest('#btnVerifyConnectors')) {
    const res = await api('/api/connectors/verify', { method: 'POST' });
    toast(res.message || 'Checked');
    return;
  }

  if (e.target.closest('#btnCopyMusePrompt')) {
    const txt = cachedMuseInfo?.prompt || $('#musePromptBox')?.value || '';
    if (txt) { await navigator.clipboard.writeText(txt); toast('Muse setup prompt copied!'); }
    return;
  }

  if (e.target.closest('#btnCopyMuseKey')) {
    const k = cachedMuseInfo?.api_key || '';
    if (k) { await navigator.clipboard.writeText(k); toast('X-API-Key copied — paste only in Muse secure form'); }
    return;
  }

  const copyHostBtn = e.target.closest('#btnCopyMuseHost');
  if (copyHostBtn) {
    const host = copyHostBtn.dataset.host || window.location.host;
    if (host) { await navigator.clipboard.writeText(host); toast(`Hostname copied: ${host}`); }
    return;
  }

  if (e.target.closest('#btnEnablePush')) {
    try {
      if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
        toast('On iPhone: tap Share -> Add to Home Screen first, then open Monobot to enable Push');
        return;
      }
      const perm = await Notification.requestPermission();
      if (perm !== 'granted') { toast('Notifications permission denied in browser'); return; }
      const reg = await navigator.serviceWorker.ready;
      const cfgPush = await api('/api/push/config');
      const pad = '='.repeat((4 - (cfgPush.public_key.length % 4)) % 4);
      const raw = atob((cfgPush.public_key + pad).replaceAll('-', '+').replaceAll('_', '/'));
      const keyArr = new Uint8Array(raw.length);
      for (let i = 0; i < raw.length; i++) keyArr[i] = raw.charCodeAt(i);
      let sub = await reg.pushManager.getSubscription();
      if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyArr });
      const j = sub.toJSON();
      await api('/api/push/subscribe', {
        method: 'POST',
        body: { endpoint: j.endpoint, keys: j.keys || {}, device: navigator.userAgent.slice(0, 80) },
      });
      toast('Mobile Push Notifications enabled!');
    } catch (err) {
      toast(err.message || 'Push setup failed (requires HTTPS / Home Screen PWA on iOS)');
    }
    return;
  }

  if (e.target.closest('#btnTestPush')) {
    try {
      const res = await api('/api/push/test', { method: 'POST' });
      toast(res.sent > 0 ? `Test notification sent to ${res.sent} device(s)!` : 'Click Enable Push on your phone/browser first');
    } catch (err) {
      toast(err.message || 'Test push failed');
    }
    return;
  }

  if (e.target.closest('#btnRotateMuseKey')) {
    const res = await api('/api/muse/rotate-key', { method: 'POST' });
    if (cachedMuseInfo) cachedMuseInfo.api_key = res.api_key;
    toast('Muse X-API-Key rotated!');
    return;
  }

  if (e.target.closest('#btnMusePing')) { await api('/api/muse/test-ping', { method: 'POST' }); toast('Ping queued in Muse inbox'); await refreshState(false); return; }

  if (e.target.closest('#btnStartTunnel')) {
    toast('Starting temporary HTTPS tunnel...');
    const res = await api('/api/tunnel/start', { method: 'POST' });
    if (res.ok) { toast(`Tunnel ready: ${res.url}`); await refreshState(false); await openSettings('muse'); }
    else toast(res.error || 'Tunnel failed');
    return;
  }

  if (e.target.closest('#btnStopTunnel')) {
    await api('/api/tunnel/stop', { method: 'POST' });
    toast('Tunnel stopped');
    await refreshState(false);
    await openSettings('muse');
    return;
  }

  const revSess = e.target.closest('[data-revoke-session]');
  if (revSess) {
    await api(`/api/auth/sessions/${revSess.dataset.revokeSession}`, { method: 'DELETE' });
    toast('Session revoked');
    await openSettings('general');
    return;
  }

  const sshTest = e.target.closest('[data-ssh-test]');
  if (sshTest) {
    toast('Testing SSH connection...');
    const res = await api(`/api/ssh/${sshTest.dataset.sshTest}/test`, { method: 'POST' });
    await refreshState(false);
    await openSettings('ssh');
    const out = $('#sshOutputBox');
    if (out) { out.hidden = false; out.textContent = res.status === 'online' ? `ONLINE (${res.elapsed_ms} ms)\n${JSON.stringify(res.vitals, null, 2)}` : `OFFLINE (${res.elapsed_ms} ms)\n${res.stderr}`; }
    return;
  }

  const sshExec = e.target.closest('[data-ssh-exec]');
  if (sshExec) {
    const cmd = window.prompt('Enter SSH command to run:', 'uptime && df -h /');
    if (!cmd) return;
    const res = await api(`/api/ssh/${sshExec.dataset.sshExec}/exec`, { method: 'POST', body: { command: cmd } });
    const out = $('#sshOutputBox');
    if (out) { out.hidden = false; out.textContent = `$ ${cmd}\n(exit ${res.returncode}, ${res.elapsed_ms} ms)\n${res.stdout}${res.stderr ? `\nSTDERR:\n${res.stderr}` : ''}`; }
    return;
  }

  const sshDep = e.target.closest('[data-ssh-deploy]');
  if (sshDep) {
    const res = await api(`/api/ssh/${sshDep.dataset.sshDeploy}/deploy-script`);
    const out = $('#sshOutputBox');
    if (out) { out.hidden = false; out.textContent = res.script; }
    try { await navigator.clipboard.writeText(res.script); toast('24/7 VPS deploy script copied!'); } catch {}
    return;
  }

  const sshDel = e.target.closest('[data-ssh-del]');
  if (sshDel) { await api(`/api/ssh/${sshDel.dataset.sshDel}`, { method: 'DELETE' }); await refreshState(false); await openSettings('ssh'); return; }

  const ctxPin = e.target.closest('[data-ctx-pin]');
  if (ctxPin) { await api(`/api/bots/${ctxPin.dataset.ctxPin}`, { method: 'PATCH', body: { is_pinned: ctxPin.dataset.val === '1' } }); hideContextMenu(); await refreshState(false); return; }
  const ctxUnread = e.target.closest('[data-ctx-unread]');
  if (ctxUnread) { await api(`/api/bots/${ctxUnread.dataset.ctxUnread}`, { method: 'PATCH', body: { is_unread: true } }); hideContextMenu(); await refreshState(false); return; }
  const ctxRen = e.target.closest('[data-ctx-rename]');
  if (ctxRen) {
    const name = window.prompt('New bot name:');
    if (name && name.trim()) { await api(`/api/bots/${ctxRen.dataset.ctxRename}`, { method: 'PATCH', body: { name: name.trim() } }); await refreshState(false); }
    hideContextMenu();
    return;
  }
  const ctxInsp = e.target.closest('[data-ctx-inspect]');
  if (ctxInsp) {
    hideContextMenu();
    await openRoom('bot', ctxInsp.dataset.ctxInspect);
    $('#inspector').hidden = false;
    $('#inspector').innerHTML = renderInspector(activeEntity(), state, inspectorTab);
    return;
  }
  const ctxArch = e.target.closest('[data-ctx-archive]');
  if (ctxArch) { await api(`/api/bots/${ctxArch.dataset.ctxArchive}`, { method: 'DELETE' }); hideContextMenu(); await refreshState(true); return; }

  const themeBtn = e.target.closest('[data-set-theme]');
  if (themeBtn) {
    const nextTheme = themeBtn.dataset.setTheme || 'light';
    applyTheme(nextTheme);
    if (state?.settings) state.settings.theme = nextTheme;
    document.querySelectorAll('[data-set-theme]').forEach((b) => {
      b.classList.toggle('active', b.dataset.setTheme === nextTheme);
    });
    try {
      await api('/api/settings', { method: 'PATCH', body: { theme: nextTheme } });
    } catch (err) {
      toast(err.message || 'Could not save theme');
    }
    return;
  }
  const delCustom = e.target.closest('[data-delete-custom-conn]');
  if (delCustom) {
    await api(`/api/connectors/custom/${delCustom.dataset.deleteCustomConn}`, { method: 'DELETE' });
    await refreshState(false);
    toast('Custom connector removed');
    return;
  }

  const delWebhook = e.target.closest('[data-delete-webhook]');
  if (delWebhook) {
    await api(`/api/webhooks/${delWebhook.dataset.deleteWebhook}`, { method: 'DELETE' });
    await refreshState(false);
    toast('Webhook deleted');
    return;
  }

  const cmdItem = e.target.closest('[data-cmd-kind]');
  if (cmdItem) {
    const kind = cmdItem.dataset.cmdKind;
    const id = cmdItem.dataset.cmdId;
    closeModal();
    if (kind === 'bot' || kind === 'team') await openRoom(kind, id);
    else if (id.startsWith('settings:')) await openSettings(id.split(':')[1]);
    else if (id === 'pair') { const data = await api('/api/pair', { method: 'POST' }); openModal(renderPairModal(data)); }
    return;
  }

  const handoffBtn = e.target.closest('[data-muse-handoff]');
  if (handoffBtn) {
    const promptTxt = handoffBtn.dataset.museHandoff || '';
    const museUrl = handoffBtn.dataset.museUrl || 'https://muse.ai/';
    if (promptTxt) {
      try { await navigator.clipboard.writeText(promptTxt); } catch { /* clipboard optional in headless */ }
    }
    toast('Authorization prompt copied — paste in Muse to tap Pay');
    window.open(museUrl, '_blank', 'noopener');
    return;
  }

  if (e.target.closest('#btnHeaderArtifacts')) {
    const pop = $('#artifactsPopover');
    if (pop) {
      pop.hidden = !pop.hidden;
      if (!pop.hidden) pop.innerHTML = renderArtifactsPopover(state, activeRoom, false);
    }
    return;
  }
  if (e.target.closest('#btnSeeAllArtifacts')) {
    const pop = $('#artifactsPopover');
    if (pop) pop.innerHTML = renderArtifactsPopover(state, activeRoom, true);
    return;
  }
  if (!e.target.closest('.artifacts-menu-wrap')) {
    const pop = $('#artifactsPopover');
    if (pop && !pop.hidden) pop.hidden = true;
  }

  if (e.target.closest('#btnRevokeOtherSessions')) {
    await api('/api/auth/sessions/revoke-others', { method: 'POST' });
    toast('Signed out all other devices');
    await openSettings('general');
    return;
  }

  if (e.target.closest('#btnComposioHelp')) {
    openModal(renderComposioGuideModal());
    return;
  }

  const propPermBtn = e.target.closest('[data-prop-perm-msg]');
  if (propPermBtn) {
    const mid = propPermBtn.dataset.propPermMsg;
    const key = propPermBtn.dataset.propPermKey;
    const msg = messages.find((m) => m.id === mid);
    const base = { ...(msg?.meta?.granted_permissions || msg?.meta?.proposed_bot?.permissions || {}), ...(proposalPermEdits.get(mid) || {}) };
    const isWrite = base[key] === 'write' || base[key] === true;
    const nextMode = isWrite ? 'read' : 'write';
    base[key] = nextMode;
    proposalPermEdits.set(mid, base);
    propPermBtn.classList.toggle('on', nextMode === 'write');
    const stEl = propPermBtn.querySelector('.cap-chip-state');
    if (stEl) stEl.textContent = nextMode === 'write' ? 'Write' : 'Read';
    return;
  }

  const approveBotBtn = e.target.closest('[data-approve-bot-msg]');
  if (approveBotBtn) {
    const mid = approveBotBtn.dataset.approveBotMsg;
    const dec = approveBotBtn.dataset.decision;
    const msg = messages.find((m) => m.id === mid);
    const perms = proposalPermEdits.get(mid) || msg?.meta?.granted_permissions || msg?.meta?.proposed_bot?.permissions || null;
    try {
      const res = await api(`/api/messages/${mid}/approve-bot`, { method: 'POST', body: { decision: dec, permissions: perms } });
      proposalPermEdits.delete(mid);
      await refreshState(true);
      toast(dec === 'approved' ? 'Bot created with your permissions' : 'Proposal declined');
      if (res?.bot_id) scrollToBottom();
    } catch (err) { toast(err.message || 'Action failed'); }
    return;
  }

  const botPermBtn = e.target.closest('[data-bot-perm-id]');
  if (botPermBtn) {
    const bid = botPermBtn.dataset.botPermId;
    const key = botPermBtn.dataset.botPermKey;
    const bot = state.bots.find((b) => b.id === bid);
    const perms = { ...(bot?.permissions || {}) };
    const isWrite = perms[key] === 'write' || perms[key] === true;
    const nextMode = isWrite ? 'read' : 'write';
    perms[key] = nextMode;
    await api(`/api/bots/${bid}`, { method: 'PATCH', body: { permissions: perms } });
    await refreshState(false);
    const cname = state.connectors.find((c) => c.id === key)?.name || state.custom_connectors?.find((c) => c.id === key)?.name || key;
    toast(`${cname} → ${nextMode === 'write' ? 'Read & Write' : 'Read-only'}`);
    return;
  }

  if (e.target.closest('#btnComposerPerms')) {
    const menu = $('#composerPermsMenu');
    const btn = $('#btnComposerPerms');
    const willOpen = menu.hidden;
    $('#composerMenu').hidden = true;
    menu.hidden = !willOpen;
    btn.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
    if (willOpen && state) menu.innerHTML = renderComposerPermsMenu(state);
    return;
  }

  const chatPermBtn = e.target.closest('[data-set-chat-perm]');
  if (chatPermBtn) {
    const val = chatPermBtn.dataset.setChatPerm;
    await api('/api/settings', { method: 'PATCH', body: { chat_permission_mode: val } });
    $('#composerPermsMenu').hidden = true;
    $('#btnComposerPerms')?.setAttribute('aria-expanded', 'false');
    await refreshState(false);
    toast(`Chat Permissions → ${val === 'allow' ? 'Allow' : 'Ask'}`);
    return;
  }

  const polBtn = e.target.closest('[data-set-policy-id]');
  if (polBtn) {
    const cid = polBtn.dataset.setPolicyId;
    const val = polBtn.dataset.setPolicyVal;
    await api(`/api/connectors/${cid}/policy`, { method: 'PATCH', body: { policy: val } });
    await refreshState(false);
    if ($('#modal').open && $('.settings-nav-btn[data-apps-tab="connectors"].active')) {
      await openSettings('connectors');
    }
    const cname = state.connectors.find((c) => c.id === cid)?.name || cid;
    toast(`${cname} → ${val === 'allow' ? 'Allow' : 'Ask'}`);
    return;
  }

  const bulkPol = e.target.closest('[data-policy-all]');
  if (bulkPol) {
    const val = bulkPol.dataset.policyAll;
    await api('/api/connectors/policy-all', { method: 'PATCH', body: { policy: val } });
    await refreshState(false);
    if ($('#modal').open && $('.settings-nav-btn[data-apps-tab="connectors"].active')) {
      await openSettings('connectors');
    }
    toast(`All connectors → ${val === 'allow' ? 'Allow' : 'Ask'}`);
    return;
  }

  const permsMenu = $('#composerPermsMenu');
  if (permsMenu && !permsMenu.hidden && !e.target.closest('#composerPermsMenu')) {
    permsMenu.hidden = true;
    $('#btnComposerPerms')?.setAttribute('aria-expanded', 'false');
  }

  const oauthBtn = e.target.closest('[data-oauth-connect]');
  if (oauthBtn) {
    const cid = oauthBtn.dataset.oauthConnect;
    try {
      const res = await api(`/api/oauth/${cid}/connect`, { method: 'POST' });
      if (res.redirect_url) {
        pendingOAuthSync = true;
        window.open(res.redirect_url, '_blank', 'noopener');
        toast(`Opening ${cid} OAuth sign-in — auto-syncs when you return`);
      }
    } catch (err) { toast(err.message || 'Enable 1-Click OAuth Hub above first'); }
    return;
  }

  const catBtn = e.target.closest('[data-cat-filter]');
  if (catBtn) {
    catalogCat = catBtn.dataset.catFilter;
    await openSettings('connectors');
    return;
  }

  if (e.target.closest('#btnRefreshCatalog')) {
    cachedCatalog = await api(`/api/oauth/catalog?q=${encodeURIComponent(catalogQuery)}&category=${encodeURIComponent(catalogCat)}&refresh=1`);
    openModal(renderSettingsShell(state, 'connectors', cachedMuseInfo, cachedMarket, marketPreview, cachedSessions, cachedCatalog, catalogCat, catalogQuery), true);
    toast('App Store catalog refreshed!');
    return;
  }

  if (e.target.closest('#btnSyncOAuth')) {
    try {
      await api('/api/oauth/sync', { method: 'POST' });
      await refreshState(false);
      await openSettings('connectors');
      toast('OAuth accounts synced!');
    } catch (err) { toast(err.message || 'Sync failed'); }
    return;
  }

  if (e.target.closest('#btnClearOAuthHub')) {
    await api('/api/oauth/hub', { method: 'DELETE' });
    await refreshState(false);
    await openSettings('connectors');
    toast('OAuth Hub disconnected');
    return;
  }

  const clrTok = e.target.closest('[data-clear-conn-token]');
  if (clrTok) {
    const cid = clrTok.dataset.clearConnToken;
    await api(`/api/connectors/${cid}/token`, { method: 'DELETE' });
    await refreshState(false);
    await openSettings('connectors');
    toast('Direct API token removed');
    return;
  }

  if (e.target.closest('#btnOpenPairFromSettings')) {
    const data = await api('/api/pair', { method: 'POST' });
    openModal(renderPairModal(data));
    return;
  }
  if (e.target.closest('#btnLogout')) { await api('/api/logout', { method: 'POST' }); window.location.reload(); }
});

document.addEventListener('change', async (e) => {
  const pol = e.target.closest('[data-connector-policy]');
  if (pol) {
    await api(`/api/connectors/${pol.dataset.connectorPolicy}/policy`, { method: 'PATCH', body: { policy: pol.value } });
    await refreshState(false);
    toast(`Policy updated: ${pol.value}`);
    return;
  }
});

document.addEventListener('submit', async (e) => {
  if (e.target.classList.contains('email-edit-form')) {
    e.preventDefault();
    const mid = e.target.dataset.emailEdit;
    const fd = new FormData(e.target);
    await api(`/api/messages/${mid}/email-draft`, {
      method: 'PATCH',
      body: { to: fd.get('to'), subject: fd.get('subject'), body: fd.get('body') },
    });
    await refreshState(true);
    toast('Draft updated!');
    return;
  }

  if (e.target.id === 'inspectorForm') {
    e.preventDefault();
    const fd = new FormData(e.target);
    await api(`/api/bots/${activeRoom.id}`, {
      method: 'PATCH',
      body: { name: fd.get('name'), role: fd.get('role'), goal: fd.get('goal') || '', instructions: fd.get('instructions'), memory: fd.get('memory') },
    });
    toast('Saved!');
    await refreshState(false);
    return;
  }

  if (e.target.id === 'addRoutineForm') {
    e.preventDefault();
    const fd = new FormData(e.target);
    await api('/api/routines', {
      method: 'POST',
      body: {
        bot_id: fd.get('bot_id'),
        title: fd.get('title'),
        prompt: fd.get('prompt') || '',
        interval_type: fd.get('interval_type'),
        schedule_time: fd.get('schedule_time') || '08:00',
        notify_only_on_change: Boolean(e.target.querySelector('[name="notify_only_on_change"]')?.checked),
      },
    });
    await refreshState(false);
    toast('Scheduled task added!');
    return;
  }

  if (e.target.id === 'spawnSubagentForm') {
    e.preventDefault();
    const fd = new FormData(e.target);
    await api(`/api/bots/${fd.get('bot_id')}/subagents`, {
      method: 'POST',
      body: { name: fd.get('name'), task: fd.get('task'), mode: fd.get('mode') || 'general' },
    });
    await refreshState(true);
    scrollToBottom();
    toast('Subagent spawned!');
    return;
  }

  if (e.target.id === 'workspaceMemoryForm') {
    e.preventDefault();
    const fd = new FormData(e.target);
    await api('/api/settings', { method: 'PATCH', body: { workspace_memory: fd.get('workspace_memory') || '' } });
    await refreshState(false);
    toast('Shared workspace memory saved!');
    return;
  }

  if (e.target.id === 'quietHoursForm') {
    e.preventDefault();
    const fd = new FormData(e.target);
    await api('/api/settings', {
      method: 'PATCH',
      body: {
        quiet_hours_enabled: Boolean(e.target.querySelector('[name="quiet_hours_enabled"]')?.checked),
        quiet_start: fd.get('quiet_start') || '23:00',
        quiet_end: fd.get('quiet_end') || '07:30',
      },
    });
    await refreshState(false);
    toast('Quiet hours saved!');
    return;
  }

  if (e.target.id === 'addWebhookForm') {
    e.preventDefault();
    const fd = new FormData(e.target);
    const res = await api('/api/webhooks', {
      method: 'POST',
      body: { name: fd.get('name'), bot_id: fd.get('bot_id') || 'bot_chief' },
    });
    e.target.reset();
    await refreshState(false);
    const box = $('#newWebhookResult');
    if (box && res.item) {
      box.hidden = false;
      box.innerHTML = `<div style="font-weight:700;font-size:13px;margin-bottom:4px">Webhook Ready (copy secret now)</div>
        <div style="font-size:12px;margin-bottom:4px">POST <code>${res.item.hook_url}</code></div>
        <div style="font-size:12px">Header <code>X-Webhook-Secret: ${res.item.secret}</code></div>`;
    }
    toast('Webhook created!');
    return;
  }

  if (e.target.id === 'onboardOAuthForm') {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api('/api/oauth/hub', { method: 'POST', body: { api_key: fd.get('api_key') } });
      await refreshState(false);
      onboardStep = 4;
      openModal(renderOnboardingModal(state, onboardStep), false);
      toast('1,500+ apps unlocked!');
    } catch (err) { toast(err.message || 'Invalid Composio API key'); }
    return;
  }

  if (e.target.id === 'oauthHubForm') {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api('/api/oauth/hub', { method: 'POST', body: { api_key: fd.get('api_key') } });
      await refreshState(false);
      await openSettings('connectors');
      toast('1-Click OAuth Hub enabled!');
    } catch (err) { toast(err.message || 'Invalid OAuth Hub key'); }
    return;
  }

  if (e.target.classList.contains('connector-token-form')) {
    e.preventDefault();
    const cid = e.target.dataset.tokenConn;
    const fd = new FormData(e.target);
    try {
      await api(`/api/connectors/${cid}/token`, {
        method: 'POST',
        body: { token: fd.get('token'), account: fd.get('account') || '' },
      });
      await refreshState(false);
      await openSettings('connectors');
      toast(`${cid} Direct API token saved!`);
    } catch (err) { toast(err.message || 'Invalid token'); }
    return;
  }

  if (e.target.id === 'addCustomConnectorForm') {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api('/api/connectors/custom', {
        method: 'POST',
        body: {
          name: fd.get('name'),
          kind: fd.get('kind') || 'mcp',
          url: fd.get('url'),
          auth_header: fd.get('auth_header') || '',
          policy: fd.get('policy') || 'ask',
        },
      });
      e.target.reset();
      await refreshState(false);
      toast('Custom connector saved!');
    } catch (err) { toast(err.message || 'Invalid connector URL'); }
    return;
  }

  if (e.target.id === 'changePasswordForm') {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api('/api/auth/password', {
        method: 'POST',
        body: { current_password: fd.get('current_password'), new_password: fd.get('new_password') },
      });
      e.target.reset();
      toast('Password updated!');
    } catch (err) { toast(err.message || 'Password update failed'); }
    return;
  }

  if (e.target.id === 'createBotForm') {
    e.preventDefault();
    const fd = new FormData(e.target);
    const created = await api('/api/bots', {
      method: 'POST',
      body: {
        name: fd.get('name'), role: fd.get('role'), goal: fd.get('goal') || '', section_id: fd.get('section_id'),
        instructions: fd.get('instructions') || '', color: fd.get('color') || createDraft.color, shape: fd.get('shape') || createDraft.shape,
      },
    });
    closeModal();
    await refreshState(false);
    await openRoom('bot', created.id);
    return;
  }

  if (e.target.id === 'createTeamForm') {
    e.preventDefault();
    const fd = new FormData(e.target);
    const members = fd.getAll('member_ids');
    if (!members.length) { toast('Select at least 1 bot'); return; }
    const created = await api('/api/teams', { method: 'POST', body: { name: fd.get('name'), description: fd.get('description') || '', member_ids: members } });
    closeModal();
    await refreshState(false);
    await openRoom('team', created.id);
    return;
  }

  if (e.target.id === 'createSectionForm') {
    e.preventDefault();
    await api('/api/sections', { method: 'POST', body: { name: new FormData(e.target).get('name') } });
    closeModal();
    await refreshState(false);
    return;
  }

  if (e.target.id === 'marketPreviewForm') {
    e.preventDefault();
    const raw = (new FormData(e.target).get('input') || '').toString().trim();
    if (!raw) return;
    try {
      const payload = raw.startsWith('http://') || raw.startsWith('https://') ? { url: raw } : { text: raw };
      marketPreview = await api('/api/marketplace/preview', { method: 'POST', body: payload });
      await openSettings('marketplace');
    } catch (err) { toast(err.message || 'Could not parse template'); }
    return;
  }

  if (e.target.id === 'emailDraftForm') {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api('/api/drafts/email', {
        method: 'POST',
        body: { bot_id: fd.get('bot_id'), to: fd.get('to') || '', subject: fd.get('subject'), body: fd.get('body') },
      });
      closeModal();
      await refreshState(true);
      scrollToBottom();
      toast('Saved .eml draft in chat!');
    } catch (err) { toast(err.message || 'Failed to save draft'); }
    return;
  }

  if (e.target.id === 'addSshForm') {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api('/api/ssh', {
        method: 'POST',
        body: { alias: fd.get('alias'), host: fd.get('host'), username: fd.get('username'), port: Number(fd.get('port') || 22), key_path: fd.get('key_path') || '' },
      });
      await refreshState(false);
      await openSettings('ssh');
      toast('SSH server added');
    } catch (err) { toast(err.message); }
  }
});

document.addEventListener('change', async (e) => {
  if (e.target.id === 'turnsSlider') {
    const val = Number(e.target.value);
    const lbl = $('#turnsLabel');
    if (lbl) lbl.textContent = String(val);
    await api('/api/settings', { method: 'PATCH', body: { max_team_turns: val } });
    await refreshState(false);
    toast(`Max turns updated to ${val}`);
  }
});

document.addEventListener('input', (e) => {
  if (e.target.id === 'cmdPaletteInput' && state) {
    const tmp = document.createElement('div');
    tmp.innerHTML = renderCommandPalette(state, e.target.value);
    const list = tmp.querySelector('#cmdPaletteList');
    if (list && $('#cmdPaletteList')) $('#cmdPaletteList').innerHTML = list.innerHTML;
  }
});

document.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    if (state) {
      openModal(renderCommandPalette(state, ''), false);
      setTimeout(() => $('#cmdPaletteInput')?.focus(), 30);
    }
  }
  if (e.key === 'Enter' && document.activeElement?.id === 'cmdPaletteInput') {
    e.preventDefault();
    $('#cmdPaletteList .cmd-item')?.click();
  }
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'b') {
    e.preventDefault();
    $('#sidebar').classList.toggle('collapsed');
  }
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'l' && selectedQuoteText) {
    e.preventDefault();
    $('#selectionQuote').click();
  }
  if (e.key === 'Escape') {
    hideContextMenu();
    $('#composerMenu').hidden = true;
    $('#mentionPopup').hidden = true;
    $('#selectionQuote').hidden = true;
    if ($('#composerPermsMenu')) $('#composerPermsMenu').hidden = true;
    $('#btnComposerPerms')?.setAttribute('aria-expanded', 'false');
  }
});

let catSearchTimer = null;
document.addEventListener('input', (e) => {
  if (e.target.id === 'catalogSearch') {
    catalogQuery = e.target.value;
    clearTimeout(catSearchTimer);
    catSearchTimer = setTimeout(async () => {
      try {
        cachedCatalog = await api(`/api/oauth/catalog?q=${encodeURIComponent(catalogQuery)}&category=${encodeURIComponent(catalogCat)}`);
        const grid = $('#catalogGrid');
        if (grid) {
          grid.innerHTML = renderCatalogCards(cachedCatalog?.items || [], state) || '<p style="font-size:12.5px;color:var(--text-muted)">No apps match your search.</p>';
        }
      } catch { /* ignore transient search errors */ }
    }, 180);
  }
});

window.addEventListener('focus', async () => {
  if (!pendingOAuthSync || !state?.oauth_hub?.configured) return;
  pendingOAuthSync = false;
  try {
    await api('/api/oauth/sync', { method: 'POST' });
    await refreshState(false);
    if ($('#modal').open && $('.settings-nav-btn[data-apps-tab="connectors"].active')) {
      await openSettings('connectors');
    }
    toast('Connected account synced!');
  } catch { /* ignore if user closed without authorizing */ }
});

init().catch((err) => {
  console.error(err);
  $('#gate').hidden = false;
});
