/* Monobot UI Renderer — Grok Bot visual parity + zero-emoji monochrome SVG iconography */

import { avatarHtml, palette, shapeNames } from './avatar.js';
import { brandLogo, icon } from './icons.js';

export function esc(str) {
  return String(str ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

export function getAllWorkspaceConnectors(state) {
  const builtIn = (state?.connectors || []).filter((c) => c.id !== 'muse');
  const custom = (state?.custom_connectors || []).map((mc) => ({
    id: mc.id,
    name: mc.name,
    status: 'connected',
    kind: mc.kind || 'mcp',
  }));
  return [...builtIn, ...custom];
}

export function renderComposioGuideModal() {
  return `<div class="modal-head">
      <div style="display:flex;align-items:center;gap:8px">${icon('help', 18)}<strong>How to get your Composio API Key (30s)</strong></div>
      <button type="button" class="icon-btn" data-close-modal aria-label="Close">${icon('close', 16)}</button>
    </div>
    <p class="settings-lead" style="margin:6px 0 12px">Do this <strong>once</strong>. After saving your key, Monobot unlocks 1-click OAuth popups for 1,500+ apps directly inside Connectors.</p>
    <video src="/assets/composio-guide.mp4" autoplay loop muted playsinline controls style="width:100%;border-radius:12px;border:1px solid var(--border);margin-bottom:12px;background:#fff;display:block"></video>
    <ol style="margin:0 0 14px;padding-left:18px;font-size:12.5px;color:var(--text-secondary);line-height:1.55">
      <li>Top-left: click <strong>Switch</strong> &rarr; choose <strong>PLATFORM</strong>.</li>
      <li>Select your project (e.g. your default workspace project).</li>
      <li>Left sidebar: open <strong>API Keys</strong>.</li>
      <li>Top-right: click <strong>+ Create API Key</strong>, copy <code>ak_...</code>, and paste it into Monobot.</li>
    </ol>
    <div style="display:flex;justify-content:flex-end;gap:8px">
      <a class="btn-secondary" style="text-decoration:none;display:inline-flex;align-items:center;gap:5px" href="https://dashboard.composio.dev/" target="_blank" rel="noopener">Open Composio ${icon('external', 12)}</a>
      <button type="button" class="btn-primary" data-close-modal>Done</button>
    </div>`;
}

export function formatBytes(n) {
  const b = Number(n) || 0;
  if (b < 1024) return `${b} B`;
  if (b < 1048576) return `${Math.ceil(b / 1024)} KB`;
  return `${(b / 1048576).toFixed(1)} MB`;
}

export function renderRichText(raw, bots = []) {
  const safe = esc(raw || '');
  let out = safe.replace(/```([\s\S]*?)```/g, (_, code) => `<pre><code>${code.trim()}</code></pre>`);
  out = out.replace(/`([^`\n]+)`/g, '<code>$1</code>');
  out = out.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/\*([^*\n]+)\*/g, '<em>$1</em>');
  out = out.replace(/^### (.+)$/gm, '<h3>$1</h3>');
  out = out.replace(/^## (.+)$/gm, '<h2>$1</h2>');
  out = out.replace(/^# (.+)$/gm, '<h1>$1</h1>');
  out = out.replace(/(?:^- .+(?:\n|$))+/gm, (block) => {
    const items = block.trim().split('\n').map((l) => `<li>${l.slice(2)}</li>`).join('');
    return `<ul>${items}</ul>`;
  });
  out = out.replace(/(?:^\d+\. .+(?:\n|$))+/gm, (block) => {
    const items = block.trim().split('\n').map((l) => `<li>${l.replace(/^\d+\.\s+/, '')}</li>`).join('');
    return `<ol>${items}</ol>`;
  });
  out = out.replace(/^&gt; (.+)$/gm, '<blockquote>$1</blockquote>');

  if (bots.length) {
    const sorted = [...bots].sort((a, b) => (b.name || '').length - (a.name || '').length);
    for (const b of sorted) {
      if (!b.name) continue;
      const escapedName = esc(b.name).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      const re = new RegExp(`@${escapedName}(?![a-zA-Z0-9_])`, 'g');
      const pill = `<button type="button" class="person-link" style="--tone:${esc(b.color || '#2563eb')}" data-open-type="bot" data-open-id="${esc(b.id)}">${avatarHtml(b, 16, false)}<span>${esc(b.name)}</span></button>`;
      out = out.replace(re, pill);
    }
  }

  out = out
    .split(/\n{2,}/)
    .map((p) => {
      const t = p.trim();
      if (!t) return '';
      if (/^<(pre|ul|ol|h1|h2|h3|blockquote)/.test(t)) return t;
      return `<p>${t.replace(/\n/g, '<br>')}</p>`;
    })
    .join('');
  return out;
}

export function renderSidebar(state, activeRoom, searchQuery) {
  const q = (searchQuery || '').trim().toLowerCase();
  const match = (item) => !q || (item.name || '').toLowerCase().includes(q) || (item.role || '').toLowerCase().includes(q);

  const pinnedBots = state.bots.filter((b) => b.is_pinned && !b.ephemeral && match(b));
  const pinnedHtml = pinnedBots
    .map((b) => {
      const active = activeRoom.type === 'bot' && activeRoom.id === b.id ? 'active' : '';
      return `<button class="pinned-tile ${active}" data-open-type="bot" data-open-id="${esc(b.id)}" data-ctx-type="bot" data-ctx-id="${esc(b.id)}">
        ${avatarHtml(b, 54, Boolean(b.is_starred))}
        <span class="pinned-label">${esc(b.name)}</span>
      </button>`;
    })
    .join('');

  const subagentsByParent = {};
  for (const b of state.bots) {
    if (b.ephemeral && b.parent_id) {
      (subagentsByParent[b.parent_id] ||= []).push(b);
    }
  }

  const cleanPreview = (txt) => String(txt || '').replace(/[`*_#]/g, '').replace(/\s+/g, ' ').trim();

  const botRowHtml = (b, isSub = false) => {
    const active = activeRoom.type === 'bot' && activeRoom.id === b.id ? 'active' : '';
    const dot = b.is_unread ? '<span class="bot-unread-dot"></span>' : '';
    const preview = b.status === 'working' ? (b.status_text || 'Working...') : cleanPreview(b.last_preview || b.role);
    return `<button class="bot-row ${isSub ? 'subagent-row' : ''} ${active}" data-open-type="bot" data-open-id="${esc(b.id)}" data-ctx-type="bot" data-ctx-id="${esc(b.id)}">
      ${avatarHtml(b, isSub ? 26 : 34, Boolean(b.is_starred))}
      <span class="bot-row-text">
        <span class="bot-row-name">${esc(b.name)}</span>
        <span class="bot-row-preview">${esc(preview)}</span>
      </span>
      ${dot}
    </button>`;
  };

  const sectionsHtml = state.sections
    .map((sec) => {
      const bots = state.bots.filter((b) => !b.is_pinned && !b.ephemeral && b.section_id === sec.id && match(b));
      const teams = state.teams.filter((t) => t.section_id === sec.id && match(t));
      if (!bots.length && !teams.length && q) return '';
      const collapsed = Boolean(sec.collapsed);
      const rows = [
        ...bots.map((b) => {
          const kids = (subagentsByParent[b.id] || []).filter(match).map((sub) => botRowHtml(sub, true)).join('');
          return botRowHtml(b, false) + kids;
        }),
        ...teams.map((t) => {
          const active = activeRoom.type === 'team' && activeRoom.id === t.id ? 'active' : '';
          const dot = t.is_unread ? '<span class="bot-unread-dot"></span>' : '';
          return `<button class="bot-row ${active}" data-open-type="team" data-open-id="${esc(t.id)}" data-ctx-type="team" data-ctx-id="${esc(t.id)}">
            ${avatarHtml({ id: t.id, color: t.color, shape: 'flower' }, 34, false)}
            <span class="bot-row-text">
              <span class="bot-row-name">${esc(t.name)}</span>
              <span class="bot-row-preview">${esc(t.last_preview || `${t.member_ids.length} bots`)}</span>
            </span>
            ${dot}
          </button>`;
        }),
      ].join('');

      return `<div class="section-block">
        <button class="section-header" data-toggle-section="${esc(sec.id)}">
          <span>${esc(sec.name)}</span>
          <span>${collapsed ? icon('chevronRight', 13) : icon('chevronDown', 13)}</span>
        </button>
        <div ${collapsed ? 'hidden' : ''}>${rows}</div>
      </div>`;
    })
    .join('');

  return { pinnedHtml, sectionsHtml };
}

export function renderMessages(messages, state, activeRoom) {
  const botMap = Object.fromEntries(state.bots.map((b) => [b.id, b]));
  return messages
    .map((m) => {
      if (m.kind === 'activity') {
        const ico = m.meta?.icon === 'routine' ? icon('clock', 13) : m.meta?.icon === 'team' ? icon('sparkles', 13) : icon('check', 13);
        return `<div class="activity-divider">${ico}<span>${esc(m.body)}</span></div>`;
      }

      if (m.kind === 'choice') {
        const meta = m.meta || {};
        const answered = Boolean(meta.answered);
        const sel = new Set(meta.selected || []);
        if (answered) {
          const chosenRows = (meta.options || [])
            .filter((o) => sel.has(o.key))
            .map((o) => `<div class="choice-opt selected" style="padding:6px 8px;cursor:default"><span class="choice-key">${esc(o.key)}</span><span>${esc(o.label)}</span></div>`)
            .join('');
          const customNote = meta.custom_text ? `<div class="choice-sub" style="margin:6px 0 0">${esc(meta.custom_text)}</div>` : '';
          return `<div class="msg-row bot"><div class="choice-card" style="padding:12px 14px"><div class="choice-title" style="margin-bottom:8px">${esc(meta.question || m.body)}</div>${chosenRows}${customNote}</div></div>`;
        }
        const optsHtml = (meta.options || [])
          .map((opt) => {
            const isSel = sel.has(opt.key) ? 'selected' : '';
            return `<button type="button" class="choice-opt ${isSel}" data-choice-msg="${esc(m.id)}" data-choice-key="${esc(opt.key)}" data-choice-multi="${meta.multi ? '1' : '0'}">
              <span class="choice-key">${esc(opt.key)}</span>
              <span>${esc(opt.label)}</span>
            </button>`;
          })
          .join('');
        const customInput = meta.allow_custom
          ? `<input type="text" class="choice-custom" data-choice-custom="${esc(m.id)}" placeholder="Something else...">`
          : '';
        return `<div class="msg-row bot">
          <div class="choice-card">
            <div class="choice-title">${esc(meta.question || m.body)}</div>
            <div class="choice-sub">${meta.multi ? 'Choose all that apply' : 'Choose one'}</div>
            <div class="choice-list">${optsHtml}</div>
            ${customInput}
            <div class="choice-footer"><button type="button" class="btn-primary" data-choice-submit="${esc(m.id)}">Done</button></div>
          </div>
        </div>`;
      }

      if (m.kind === 'email_approval') {
        const meta = m.meta || {};
        const em = meta.email || {};
        const dec = meta.decision || 'pending';
        const pillText = dec === 'approved'
          ? `${icon('check', 11)} Sent via Muse`
          : dec === 'declined' ? 'Discarded' : 'Draft';
        const pillCls = dec === 'approved' ? 'done' : dec === 'declined' ? 'failed' : 'working';
        const emailHandoff = meta.execution?.handoff_prompt || '';
        return `<div class="msg-row bot" data-msg-id="${esc(m.id)}">
          <div class="delegation-card" style="min-width:min(440px,88vw)">
            <div class="delegation-head">
              <div style="font-weight:700;font-size:13.5px;display:flex;align-items:center;gap:6px">${icon('send', 14)}<span>${esc(em.subject || 'New Email')}</span></div>
              <span class="delegation-pill ${pillCls}" style="display:inline-flex;align-items:center;gap:4px">${pillText}</span>
            </div>
            <div data-email-view="${esc(m.id)}">
              <div style="font-size:12px;color:var(--text-muted);margin-bottom:8px">To: <strong style="color:var(--text-primary)">${esc(em.to || '')}</strong></div>
              <div style="font-size:13px;line-height:1.5;color:var(--text-primary);background:var(--bg-canvas);border:1px solid var(--border);border-radius:12px;padding:10px 12px;white-space:pre-wrap;margin-bottom:10px">${esc(em.body || '')}</div>
              ${
                dec === 'pending'
                  ? `<div style="display:flex;gap:8px;flex-wrap:wrap">
                       <button type="button" class="btn-primary" data-approve-msg="${esc(m.id)}" data-decision="approved">Send email</button>
                       <button type="button" class="btn-secondary" data-edit-email="${esc(m.id)}">Edit draft</button>
                       <button type="button" class="btn-secondary" data-approve-msg="${esc(m.id)}" data-decision="declined">Discard</button>
                     </div>`
                  : dec === 'approved' && emailHandoff
                  ? `<div style="display:flex;justify-content:flex-end">
                       <button type="button" class="btn-secondary" style="font-size:12px;padding:5px 10px" data-muse-handoff="${esc(emailHandoff)}" data-muse-url="${esc(meta.execution?.muse_url || 'https://muse.ai/')}">Confirm in Muse →</button>
                     </div>`
                  : ''
              }
            </div>
            ${
              dec === 'pending'
                ? `<form class="email-edit-form" data-email-edit="${esc(m.id)}" hidden>
                     <div class="field" style="margin-bottom:6px"><label>To</label><input name="to" type="email" value="${esc(em.to || '')}" required></div>
                     <div class="field" style="margin-bottom:6px"><label>Subject</label><input name="subject" value="${esc(em.subject || '')}" required></div>
                     <div class="field" style="margin-bottom:10px"><label>Message</label><textarea name="body" rows="4" required>${esc(em.body || '')}</textarea></div>
                     <div style="display:flex;gap:8px">
                       <button type="submit" class="btn-primary">Save draft</button>
                       <button type="button" class="btn-secondary" data-cancel-email-edit="${esc(m.id)}">Cancel</button>
                     </div>
                   </form>`
                : ''
            }
          </div>
        </div>`;
      }

      if (m.kind === 'permission_request') {
        const meta = m.meta || {};
        const dec = meta.decision || 'pending';
        const reqBot = botMap[meta.requester_bot_id] || {
          id: meta.requester_bot_id || m.id,
          name: meta.requester_name || 'Specialist',
          color: meta.requester_color || '#8b5cf6',
          shape: meta.requester_shape || 'drop',
        };
        const tierMap = { ceo: 'CEO Approval', coo_for_ceo: 'COO → CEO', coo: 'COO Review' };
        const tierLabel = tierMap[meta.target_tier] || 'Approval';
        const pillHtml = dec === 'approved' ? `${icon('check', 11)} Approved` : dec === 'declined' ? 'Declined' : tierLabel;
        const pillCls = dec === 'approved' ? 'done' : dec === 'declined' ? 'failed' : 'working';
        return `<div class="msg-row bot" data-msg-id="${esc(m.id)}">
          <div class="delegation-card" style="min-width:min(440px,88vw)">
            <div class="delegation-head">
              <button type="button" class="person-link" style="--tone:${esc(reqBot.color)}" data-open-type="bot" data-open-id="${esc(reqBot.id)}">
                ${avatarHtml(reqBot, 16, false)}<span>${esc(reqBot.name)}</span>
              </button>
              <span class="delegation-pill ${pillCls}" style="display:inline-flex;align-items:center;gap:4px">${pillHtml}</span>
            </div>
            <div style="font-weight:600;font-size:13.5px;margin-bottom:4px">${esc(meta.action || m.body)}</div>
            ${meta.detail ? `<div style="font-size:12.5px;color:var(--text-secondary);margin-bottom:8px">${esc(meta.detail)}</div>` : ''}
            ${meta.coo_recommendation ? `<div style="font-size:12px;background:var(--bg-canvas);border:1px solid var(--border);border-radius:10px;padding:7px 10px;margin-bottom:10px"><strong>Mono:</strong> ${esc(meta.coo_recommendation)}</div>` : ''}
            ${
              dec === 'pending'
                ? `<div style="display:flex;gap:8px">
                     <button type="button" class="btn-primary" data-approve-msg="${esc(m.id)}" data-decision="approved">Approve</button>
                     <button type="button" class="btn-secondary" data-approve-msg="${esc(m.id)}" data-decision="declined">Decline</button>
                   </div>`
                : ''
            }
          </div>
        </div>`;
      }

      if (m.kind === 'calendar_event') {
        const meta = m.meta || {};
        return `<div class="msg-row bot" data-msg-id="${esc(m.id)}">
          <div class="delegation-card" style="min-width:min(420px,88vw)">
            <div class="delegation-head">
              <div style="font-weight:700;font-size:13.5px;display:flex;align-items:center;gap:6px">${icon('clock', 14)}<span>${esc(meta.title || m.body)}</span></div>
              <span class="delegation-pill done" style="display:inline-flex;align-items:center;gap:4px">${icon('check', 11)} Added</span>
            </div>
            <div style="font-size:12.5px;color:var(--text-secondary)">${esc(meta.when || '')}${meta.detail ? ` · ${esc(meta.detail)}` : ''}</div>
          </div>
        </div>`;
      }

      if (m.kind === 'bot_proposal') {
        const meta = m.meta || {};
        const dec = meta.decision || 'pending';
        const prop = meta.proposed_bot || {};
        const perms = meta.granted_permissions || prop.permissions || {};
        const botAvatarObj = { id: meta.created_bot_id || m.id, color: prop.color || '#8b5cf6', shape: prop.shape || 'drop' };
        const pillHtml = dec === 'approved' ? `${icon('check', 11)} Created` : dec === 'declined' ? 'Declined' : 'New Specialist';
        const pillCls = dec === 'approved' ? 'done' : dec === 'declined' ? 'failed' : 'working';
        const conns = getAllWorkspaceConnectors(state);
        const chipsHtml = conns.map((c) => {
          const isWrite = perms[c.id] === 'write' || perms[c.id] === true;
          if (dec === 'pending') {
            return `<button type="button" class="cap-chip ${isWrite ? 'on' : ''}" data-prop-perm-msg="${esc(m.id)}" data-prop-perm-key="${esc(c.id)}">
              <span class="cap-chip-left">${brandLogo(c.id, 15)}<span>${esc(c.name)}</span></span>
              <span class="cap-chip-state">${isWrite ? 'Write' : 'Read'}</span>
            </button>`;
          }
          return `<div class="cap-chip readonly ${isWrite ? 'on' : ''}">
            <span class="cap-chip-left">${brandLogo(c.id, 15)}<span>${esc(c.name)}</span></span>
            <span class="cap-chip-state">${isWrite ? 'Write' : 'Read'}</span>
          </div>`;
        }).join('');
        return `<div class="msg-row bot" data-msg-id="${esc(m.id)}">
          <div class="delegation-card" style="min-width:min(460px,88vw)">
            <div class="delegation-head">
              <div style="display:flex;align-items:center;gap:8px;min-width:0">
                ${avatarHtml(botAvatarObj, 24, false)}
                <div style="min-width:0">
                  <div style="font-weight:700;font-size:13.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(prop.name || 'New Specialist')}</div>
                  <div style="font-size:11.5px;color:var(--text-muted)">${esc(prop.role || 'Specialist')}</div>
                </div>
              </div>
              <span class="delegation-pill ${pillCls}" style="display:inline-flex;align-items:center;gap:4px">${pillHtml}</span>
            </div>
            ${prop.goal ? `<div style="font-size:12.5px;color:var(--text-primary);margin-bottom:4px"><strong>Goal:</strong> ${esc(prop.goal)}</div>` : ''}
            ${meta.rationale ? `<div style="font-size:12px;color:var(--text-secondary)">${esc(meta.rationale)}</div>` : ''}
            <div style="font-size:11px;font-weight:700;color:var(--text-muted);text-transform:uppercase;margin-top:8px">Connector Access (click to toggle Read / Write)</div>
            <div class="cap-grid">${chipsHtml}</div>
            ${
              dec === 'pending'
                ? `<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:4px">
                     <button type="button" class="btn-primary" data-approve-bot-msg="${esc(m.id)}" data-decision="approved">Create Bot &amp; Grant</button>
                     <button type="button" class="btn-secondary" data-approve-bot-msg="${esc(m.id)}" data-decision="declined">Decline</button>
                   </div>`
                : dec === 'approved' && meta.created_bot_id
                ? `<div style="display:flex;justify-content:flex-end;margin-top:4px">
                     <button type="button" class="person-link" style="--tone:${esc(prop.color || '#8b5cf6')}" data-open-type="bot" data-open-id="${esc(meta.created_bot_id)}">
                       ${avatarHtml(botAvatarObj, 16, false)}<span>Open ${esc(prop.name || 'Bot')} →</span>
                     </button>
                   </div>`
                : ''
            }
          </div>
        </div>`;
      }

      if (m.kind === 'delegation') {
        const meta = m.meta || {};
        const isRunning = meta.status === 'running';
        const rows = (meta.items || [])
          .map((it) => {
            const botObj = botMap[it.bot_id] || { id: it.bot_id, color: it.color || '#8b5cf6', shape: it.shape || 'drop' };
            const pillCls = it.status === 'done' ? 'done' : it.status === 'failed' ? 'failed' : 'working';
            return `<div class="delegation-row">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px">
                <button type="button" class="person-link" style="--tone:${esc(botObj.color || '#8b5cf6')}" data-open-type="bot" data-open-id="${esc(it.bot_id)}">
                  ${avatarHtml(botObj, 16, false)}<span>${esc(it.name || botObj.name || it.bot_id)}</span>
                </button>
                <span class="delegation-pill ${pillCls}">${esc(it.status || 'working')}</span>
              </div>
              <div class="delegation-order">${esc(it.order || '')}</div>
              ${it.summary ? `<div class="delegation-summary">${esc(it.summary)}</div>` : ''}
            </div>`;
          })
          .join('');
        return `<div class="msg-row bot" data-msg-id="${esc(m.id)}">
          <div class="delegation-card">
            <div class="delegation-head">
              <div style="font-weight:700;font-size:13.5px">${esc(meta.title || m.body)}</div>
              <span class="delegation-status ${isRunning ? 'running' : 'done'}">${isRunning ? 'Holding thread · Running' : 'Completed'}</span>
            </div>
            <div class="delegation-list">${rows}</div>
            ${meta.team_id ? `<div style="margin-top:10px;display:flex;gap:8px"><button type="button" class="btn-secondary" data-open-type="team" data-open-id="${esc(meta.team_id)}">Open ${esc(meta.team_name || 'Dream Team')}</button></div>` : ''}
          </div>
        </div>`;
      }

      if (m.kind === 'subagent') {
        const meta = m.meta || {};
        const subBot = botMap[meta.subagent_id];
        const isPromoted = subBot && !subBot.ephemeral;
        const modeMap = { explore: 'Explore · Read-Only', plan: 'Plan · Blueprint', general: 'Worker' };
        const modeLabel = modeMap[meta.mode || subBot?.subagent_mode || 'general'] || 'Worker';
        return `<div class="msg-row bot">
          <div class="subagent-card">
            <div class="subagent-head">
              <div style="display:flex;align-items:center;gap:8px">
                ${avatarHtml({ id: meta.subagent_id || m.id, color: meta.color || '#14b3a5', shape: meta.shape || 'drop' }, 28, false)}
                <div>
                  <div style="font-weight:700;font-size:13.5px">${esc(meta.name || 'Temp Worker')}</div>
                  <div style="font-size:11.5px;color:var(--text-muted)">Temporary Subagent · ${esc(modeLabel)}</div>
                </div>
              </div>
              <span class="subagent-pill">${esc(meta.status || 'done')}</span>
            </div>
            <div style="font-size:13px;margin-bottom:6px">${esc(meta.task || m.body)}</div>
            ${meta.output ? `<div style="font-size:12.5px;color:var(--text-secondary);margin-bottom:10px">${esc(meta.output)}</div>` : ''}
            <div style="display:flex;gap:8px;flex-wrap:wrap">
              ${meta.subagent_id ? `<button type="button" class="btn-secondary" data-open-type="bot" data-open-id="${esc(meta.subagent_id)}">Open Chat</button>` : ''}
              ${meta.subagent_id && !isPromoted ? `<button type="button" class="btn-primary" data-promote-sub="${esc(meta.subagent_id)}">Promote to Bot</button>` : ''}
              ${isPromoted ? `<span class="approval-badge approved">Promoted</span>` : ''}
            </div>
          </div>
        </div>`;
      }

      if (m.kind === 'approval' || m.kind === 'web_capture') {
        const meta = m.meta || {};
        const p = meta.product || {};
        const shot = meta.screenshot;
        const dec = meta.decision || 'pending';
        const hasPrice = Boolean(p.price);
        const priceLabel = hasPrice ? `${p.price} ${p.currency || ''}`.trim() : '';
        const imgSrc = shot?.url || p.image || '';
        const imgHtml = imgSrc
          ? `<button type="button" style="border:none;background:none;padding:0;cursor:pointer" data-open-media="${esc(shot?.id || '')}" data-media-url="${esc(imgSrc)}" data-media-name="${esc(p.title || 'Web Capture')}" data-media-mime="image/png">
               <img class="product-img" src="${esc(imgSrc)}" alt="${esc(p.title || 'Web page')}">
             </button>`
          : `<div class="product-img" style="display:flex;align-items:center;justify-content:center;color:var(--text-muted)">${icon('globe', 26)}</div>`;

        const handoffPrompt = meta.execution?.handoff_prompt || '';
        const museUrl = meta.execution?.muse_url || 'https://muse.ai/';
        const footHtml = m.kind === 'approval'
          ? (dec === 'pending'
              ? `<div style="font-size:12.5px;color:var(--text-secondary)">Approve purchase via Muse Vault?</div>
                 <div class="approval-actions">
                   <button type="button" class="btn-primary" data-approve-msg="${esc(m.id)}" data-decision="approved">Approve Purchase via Muse Vault</button>
                   <button type="button" class="btn-secondary" data-approve-msg="${esc(m.id)}" data-decision="declined">Decline</button>
                   ${p.url ? `<a class="btn-secondary" style="text-decoration:none" href="${esc(p.url)}" target="_blank" rel="noopener">Open</a>` : ''}
                 </div>`
              : dec === 'approved'
              ? `<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                   <span class="approval-badge approved" style="display:inline-flex;align-items:center;gap:4px">${icon('check', 11)} Approved · Ready in Muse Vault</span>
                 </div>
                 ${
                   handoffPrompt
                     ? `<div class="approval-actions" style="margin-top:8px">
                          <button type="button" class="btn-primary" data-muse-handoff="${esc(handoffPrompt)}" data-muse-url="${esc(museUrl)}">Confirm &amp; Pay in Muse Vault →</button>
                          <button type="button" class="btn-secondary" data-copy-text="${esc(handoffPrompt)}">Copy Prompt</button>
                        </div>`
                     : ''
                 }`
              : `<span class="approval-badge declined">Declined</span>`)
          : `<div class="approval-actions" style="margin-top:0">
               ${imgSrc ? `<button type="button" class="btn-secondary" data-open-media="${esc(shot?.id || '')}" data-media-url="${esc(imgSrc)}" data-media-name="${esc(p.title || 'Web Capture')}" data-media-mime="image/png">Inspect Capture</button>` : ''}
               ${p.url ? `<a class="btn-secondary" style="text-decoration:none" href="${esc(p.url)}" target="_blank" rel="noopener">Open Page</a>` : ''}
             </div>`;

        return `<div class="msg-row bot">
          <div class="product-card">
            <div class="product-card-top">
              ${imgHtml}
              <div class="product-meta">
                <div class="product-site">${esc(p.site_name || 'Web Capture')}</div>
                <div class="product-title">${esc(p.title || 'Web Page')}</div>
                ${priceLabel ? `<span class="product-price-pill">${esc(priceLabel)}</span>` : `<div style="font-size:12px;color:var(--text-secondary)">${esc(p.description || '')}</div>`}
              </div>
            </div>
            <div class="product-card-foot">
              ${footHtml}
              ${m.kind === 'approval' ? `<div style="font-size:11px;color:var(--text-muted);margin-top:8px">${esc(meta.vault_note || 'Monobot never stores credit cards.')}</div>` : ''}
            </div>
          </div>
        </div>`;
      }

      if (m.kind === 'connector') {
        const meta = m.meta || {};
        const conn = state.connectors.find((c) => c.id === meta.connector_id);
        const status = conn ? conn.status : (meta.status || 'disconnected');
        const label = status === 'connected' ? `Connected${conn?.account_label ? ` · ${conn.account_label}` : ''}` : 'Not connected';
        const isVault = meta.connector_id === 'muse_vault';
        const ctaText = status === 'connected' ? 'Manage' : (isVault ? 'Open Muse Vault →' : 'Connect in Connectors →');
        const btnClass = status === 'connected' ? 'btn-secondary' : 'btn-primary';
        const logoHtml = brandLogo(isVault ? 'muse' : meta.connector_id, 20);
        const actionEl = isVault
          ? `<a class="${btnClass}" style="text-decoration:none" href="${esc(meta.url || 'https://muse.ai/')}" target="_blank" rel="noopener">${ctaText}</a>`
          : `<button type="button" class="${btnClass}" data-open-connector="${esc(meta.connector_id || '')}">${ctaText}</button>`;
        return `<div class="msg-row bot">
          <div class="connector-card">
            <div class="connector-top">
              <div class="connector-info">
                <span class="brand-logo-box">${logoHtml}</span>
                <div>
                  <div class="connector-name">${esc(meta.name || 'Connector')}</div>
                  <div class="connector-status ${status === 'connected' ? 'connected' : ''}">${esc(label)}</div>
                </div>
              </div>
              ${actionEl}
            </div>
            <p class="connector-disclaimer">Authorized securely in Muse (muse.ai). Monobot never stores your passwords.</p>
          </div>
        </div>`;
      }

      const isUser = m.sender_role === 'user';
      const senderBot = m.sender_bot_id ? botMap[m.sender_bot_id] : null;
      const showSender = !isUser && activeRoom.type === 'team' && senderBot;
      const senderHeader = showSender
        ? `<div class="msg-sender-label">${avatarHtml(senderBot, 18, false)}<span>${esc(senderBot.name)}</span></div>`
        : '';

      const sentAttachments = (m.meta?.attachments || [])
        .map((f) => {
          const url = f.previewUrl || `/api/files/${esc(f.id)}`;
          const mime = f.mime || '';
          const isVideo = Boolean(f.isVideo) || mime.startsWith('video/') || /\.(mp4|webm|mov|m4v)$/i.test(f.filename || '');
          const isAudio = mime.startsWith('audio/') || /\.(mp3|wav|ogg|m4a)$/i.test(f.filename || '');
          const isImg = Boolean(f.isImage) || mime.startsWith('image/') || /\.(png|jpe?g|gif|webp|avif)$/i.test(f.filename || '');
          const resolvedMime = isVideo ? 'video/mp4' : isAudio ? 'audio/mpeg' : mime;
          if (isImg) {
            return `<button type="button" style="border:none;background:none;padding:0;cursor:pointer" data-open-media="${esc(f.id)}" data-media-url="${url}" data-media-name="${esc(f.filename)}" data-media-mime="${esc(resolvedMime)}"><img class="sent-img" src="${url}" alt="${esc(f.filename)}"></button>`;
          }
          if (isVideo) {
            return `<div class="sent-video-wrap"><video class="sent-video" src="${url}" controls playsinline preload="metadata"></video><button type="button" class="sent-video-open" data-open-media="${esc(f.id)}" data-media-url="${url}" data-media-name="${esc(f.filename)}" data-media-mime="${esc(resolvedMime)}">${icon('external', 12)}<span>${esc(f.filename)}</span></button></div>`;
          }
          if (isAudio) {
            return `<div class="sent-audio-wrap"><audio class="sent-audio" src="${url}" controls preload="metadata"></audio><div style="font-size:11px;color:var(--text-muted);margin-top:2px">${esc(f.filename)}</div></div>`;
          }
          return `<button type="button" class="sent-file-link" style="border:none;cursor:pointer" data-open-media="${esc(f.id)}" data-media-url="${url}" data-media-name="${esc(f.filename)}" data-media-mime="${esc(resolvedMime)}">${icon('file', 15)}<span>${esc(f.filename)}</span><span style="opacity:.65">(${formatBytes(f.size)})</span></button>`;
        })
        .join('');
      const attBlock = sentAttachments ? `<div class="sent-files">${sentAttachments}</div>` : '';

      const handoffs = (m.meta?.handoffs || [])
        .map(
          (h) => `<button type="button" class="person-link" style="--tone:${esc(h.color || '#8b5cf6')}" data-open-type="bot" data-open-id="${esc(h.id)}">
            ${avatarHtml(h, 16, false)}<span>${esc(h.name)}</span>
          </button>`
        )
        .join('');
      const handoffBlock = handoffs ? `<div class="handoff-row">${handoffs}</div>` : '';

      const art = m.meta?.artifact;
      const artBlock = art
        ? `<button type="button" class="artifact-card" data-open-artifact="${esc(art.id)}">
            <span class="artifact-icon">${icon('file', 16)}</span>
            <span>
              <div class="artifact-title">${esc(art.title || art.filename)}</div>
              <div class="artifact-meta">${esc(art.filename)} · ${formatBytes(art.size)} · Open in Split Canvas</div>
            </span>
          </button>`
        : '';

      const reactions = (m.reactions || [])
        .map((e) => `<button type="button" class="reaction-pill" data-react-msg="${esc(m.id)}" data-react-emoji="${esc(e)}">${esc(e)}</button>`)
        .join('');
      const reactionsBlock = reactions ? `<div class="reactions-bar">${reactions}</div>` : '';

      const srcLabel = m.meta?.source ? String(m.meta.source).charAt(0).toUpperCase() + String(m.meta.source).slice(1) : '';
      const receiptBlock = !isUser && srcLabel
        ? `<details class="msg-receipt"><summary>${icon('shield', 11)}<span>${esc(srcLabel)}</span></summary><div class="msg-receipt-body">Engine: ${esc(m.meta.source)}${m.meta.run_ref ? `\nRun Ref: ${esc(m.meta.run_ref)}` : ''}\nTime: ${esc(m.created_at)}</div></details>`
        : '';

      return `<div class="msg-row ${isUser ? 'user' : 'bot'}" data-msg-id="${esc(m.id)}">
        ${senderHeader}
        ${attBlock}
        <div class="bubble">${renderRichText(m.body, state.bots)}${handoffBlock}${artBlock}</div>
        ${reactionsBlock}
        ${receiptBlock}
        <div class="msg-actions">
          <button type="button" class="msg-act-btn" data-react-msg="${esc(m.id)}" data-react-emoji="+1" title="Upvote">${icon('thumbsUp', 13)}</button>
          <button type="button" class="msg-act-btn" data-copy-text="${esc(m.body)}" title="Copy">${icon('copy', 13)}</button>
          ${!isUser ? `<button type="button" class="msg-act-btn" data-speak-text="${esc(m.body)}" title="Read aloud">${icon('volume', 13)}</button>` : ''}
        </div>
      </div>`;
    })
    .join('');
}

export function renderSplitCanvas(item) {
  if (!item) return '';
  const name = item.filename || item.title || 'Document';
  const mime = item.mime || '';
  let bodyHtml = '';

  if (item.kind === 'artifact') {
    bodyHtml = `<div class="split-prose">${renderRichText(item.content || '')}</div>`;
  } else if (mime.startsWith('image/')) {
    bodyHtml = `<div style="text-align:center"><img class="split-media-frame" style="background:transparent;margin:0 auto" src="${esc(item.url)}" alt="${esc(name)}"></div>`;
  } else if (mime.startsWith('video/')) {
    bodyHtml = `<video class="split-media-frame" controls playsinline src="${esc(item.url)}"></video>`;
  } else if (mime.startsWith('audio/')) {
    bodyHtml = `<div class="card-box" style="max-width:520px;margin:40px auto;text-align:center">
      <div style="margin-bottom:12px;font-weight:700">${esc(name)}</div>
      <audio controls style="width:100%" src="${esc(item.url)}"></audio>
    </div>`;
  } else if (mime === 'application/pdf') {
    bodyHtml = `<iframe class="split-pdf-frame" src="${esc(item.url)}" title="${esc(name)}"></iframe>`;
  } else {
    bodyHtml = `<div class="card-box"><pre style="margin:0;white-space:pre-wrap">${esc(item.content || 'Preview unavailable — click Download.')}</pre></div>`;
  }

  const copyBtn = item.content
    ? `<button type="button" class="circle-icon-btn" data-copy-text="${esc(item.content)}" title="Copy content">${icon('copy', 15)}</button>`
    : '';
  const dlHref = item.kind === 'artifact' ? `/api/artifacts/${esc(item.id)}/download` : item.url;

  return `<div class="split-canvas-header">
      <div class="split-filename-pill">${icon('file', 14)}<span>${esc(name)}</span></div>
      <div class="split-actions">
        ${copyBtn}
        ${dlHref ? `<a class="circle-icon-btn" href="${esc(dlHref)}" download="${esc(name)}" title="Download">${icon('download', 15)}</a>` : ''}
        <button type="button" class="circle-icon-btn" id="btnCloseSplitCanvas" title="Close">${icon('close', 15)}</button>
      </div>
    </div>
    <div class="split-canvas-body">${bodyHtml}</div>`;
}

export function renderFileTray(files) {
  if (!files.length) return '';
  return files
    .map((f) => {
      const thumb = f.previewUrl && f.isVideo
        ? `<video class="fc-thumb" src="${esc(f.previewUrl)}" muted playsinline></video>`
        : f.previewUrl
        ? `<img class="fc-thumb" src="${esc(f.previewUrl)}" alt="">`
        : `<span class="fc-ico">${icon('file', 16)}</span>`;
      return `<div class="file-chip">
        ${thumb}
        <div class="fc-meta">
          <span class="fc-name">${esc(f.filename)}</span>
          <span class="fc-size">${f.uploading ? 'Uploading...' : formatBytes(f.size)}</span>
        </div>
        <button type="button" class="icon-btn" style="width:24px;height:24px" data-remove-file="${esc(f.id)}" title="Remove">${icon('close', 13)}</button>
      </div>`;
    })
    .join('');
}

export function renderAvatarPicker(color, shape, botId = '') {
  const swatches = palette
    .map((c) => `<button type="button" class="swatch ${color === c ? 'active' : ''}" style="background:${c}" data-pick-color="${c}" data-bot-id="${esc(botId)}" title="${c}"></button>`)
    .join('');
  const tiles = shapeNames
    .map(
      (s) => `<button type="button" class="shape-tile ${shape === s ? 'active' : ''}" data-pick-shape="${s}" data-bot-id="${esc(botId)}">
        ${avatarHtml({ id: `prev_${s}`, color, shape: s }, 28, false)}
        <span>${s}</span>
      </button>`
    )
    .join('');
  return `<div class="field"><label>Color</label><div class="swatch-row">${swatches}</div></div>
    <div class="field"><label>Shape</label><div class="shape-grid">${tiles}</div></div>`;
}

export function renderInspector(bot, state, tab = 'activity') {
  if (!bot) return '';
  const routines = state.routines.filter((r) => r.bot_id === bot.id);
  const subagents = state.bots.filter((b) => b.ephemeral && b.parent_id === bot.id);
  const botArtifacts = state.artifacts.filter((a) => a.bot_id === bot.id || a.room_id === bot.id);
  const botFiles = (state.attachments || []).filter((f) => f.room_id === bot.id);

  let body = '';
  if (tab === 'activity') {
    const rtnHtml = routines.length
      ? routines
          .map(
            (r) => `<div class="card-box" style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:10px 12px">
              <div style="min-width:0">
                <div style="font-weight:600;font-size:13px;display:flex;align-items:center;gap:5px">${icon('clock', 13)}<span>${esc(r.title)}</span></div>
                <div style="font-size:11.5px;color:var(--text-muted)">${esc(r.interval_type || r.days)} · ${esc(r.schedule_time)}</div>
              </div>
              <div style="display:flex;align-items:center;gap:4px">
                <button type="button" class="icon-btn" style="width:26px;height:26px" data-run-routine="${esc(r.id)}" title="Run now">${icon('play', 12)}</button>
                <button type="button" class="icon-btn" style="width:26px;height:26px;color:var(--text-muted)" data-delete-routine="${esc(r.id)}" title="Delete routine">${icon('close', 12)}</button>
                <button type="button" class="ios-switch ${r.active ? 'on' : ''}" data-toggle-routine="${esc(r.id)}" data-routine-active="${r.active ? '0' : '1'}" aria-label="Toggle routine"></button>
              </div>
            </div>`
          )
          .join('')
      : '<p style="font-size:12px;color:var(--text-muted);margin:0 0 8px">No scheduled tasks yet.</p>';

    const subHtml = subagents.length
      ? subagents
          .map(
            (s) => `<div class="card-box" style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:10px 12px">
              <div style="display:flex;align-items:center;gap:8px;min-width:0">
                ${avatarHtml(s, 26, false)}
                <div style="min-width:0">
                  <div style="font-weight:600;font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(s.name)}</div>
                  <div style="font-size:11px;color:var(--text-muted)">${esc(s.status)}</div>
                </div>
              </div>
              <button type="button" class="btn-secondary" style="padding:4px 10px;font-size:11.5px" data-promote-sub="${esc(s.id)}">Promote</button>
            </div>`
          )
          .join('')
      : '<p style="font-size:12px;color:var(--text-muted);margin:0">No temporary subagents spawned.</p>';

    body = `<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <span style="font-size:12px;font-weight:700;color:var(--text-muted);text-transform:uppercase">Upcoming Schedules</span>
        <button type="button" id="btnPresetMorning" class="btn-secondary" style="padding:3px 9px;font-size:11px">08:00 Daily Brief</button>
      </div>
      ${rtnHtml}
      <form id="addRoutineForm" class="card-box" style="padding:10px 12px;margin-bottom:16px">
        <input type="hidden" name="bot_id" value="${esc(bot.id)}">
        <div class="field" style="margin-bottom:6px"><input name="title" placeholder="Routine title (e.g. Daily 08:00 Summary)..." required></div>
        <div class="field" style="margin-bottom:8px"><input name="prompt" placeholder="What should this bot check or summarize?"></div>
        <div style="display:flex;gap:6px">
          <select name="interval_type" style="flex:1;padding:6px 8px;border-radius:8px;border:1px solid var(--border-strong);background:var(--bg-input);font-size:12.5px">
            <option value="daily">Daily</option>
            <option value="weekdays">Weekdays</option>
            <option value="hourly">Every hour</option>
            <option value="every_2h">Every 2 hours</option>
            <option value="every_4h">Every 4 hours</option>
          </select>
          <input type="time" name="schedule_time" value="08:00" style="width:92px;padding:5px 7px;border-radius:8px;border:1px solid var(--border-strong);background:var(--bg-input);font-size:12px">
          <button type="submit" class="btn-primary" style="padding:6px 12px;font-size:12.5px">Add</button>
        </div>
        <label style="display:flex;align-items:center;gap:6px;font-size:11.5px;color:var(--text-muted);margin-top:7px;cursor:pointer">
          <input type="checkbox" name="notify_only_on_change" checked>
          <span>Notify only on real change (no spam)</span>
        </label>
      </form>
      <div style="font-size:12px;font-weight:700;color:var(--text-muted);text-transform:uppercase;margin-bottom:6px">Temporary Subagents</div>
      ${subHtml}
      <form id="spawnSubagentForm" class="card-box" style="padding:10px 12px;margin-top:8px">
        <input type="hidden" name="bot_id" value="${esc(bot.id)}">
        <div class="field" style="margin-bottom:6px"><input name="name" placeholder="Subagent name (e.g. Scraper)" required></div>
        <div class="field" style="margin-bottom:6px"><input name="task" placeholder="Scoped task..." required></div>
        <div class="field" style="margin-bottom:8px">
          <select name="mode" style="width:100%;padding:6px 8px;border-radius:8px;border:1px solid var(--border-strong);background:var(--bg-input);font-size:12.5px">
            <option value="general">Worker (General-purpose)</option>
            <option value="explore">Explore (Read-only research)</option>
            <option value="plan">Plan (Architecture blueprint)</option>
          </select>
        </div>
        <button type="submit" class="btn-secondary" style="width:100%">Spawn Subagent</button>
      </form>`;
  } else if (tab === 'library') {
    const items = [
      ...botArtifacts.map((a) => `<button type="button" class="card-box" style="width:100%;text-align:left;cursor:pointer;display:flex;justify-content:space-between;align-items:center" data-open-artifact="${esc(a.id)}">
        <span style="display:flex;align-items:center;gap:8px;min-width:0">${icon('file', 15)}<span style="font-weight:600;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(a.title)}</span></span>
        <span style="font-size:11px;color:var(--text-muted)">${formatBytes(a.size)}</span>
      </button>`),
      ...botFiles.map((f) => `<button type="button" class="card-box" style="width:100%;text-align:left;cursor:pointer;display:flex;justify-content:space-between;align-items:center" data-open-media="${esc(f.id)}" data-media-url="/api/files/${esc(f.id)}" data-media-name="${esc(f.filename)}" data-media-mime="${esc(f.mime)}">
        <span style="display:flex;align-items:center;gap:8px;min-width:0">${icon('image', 15)}<span style="font-weight:600;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(f.filename)}</span></span>
        <span style="font-size:11px;color:var(--text-muted)">${formatBytes(f.size)}</span>
      </button>`),
    ].join('');
    body = items || '<p style="font-size:12.5px;color:var(--text-muted)">Files, markdown briefs, videos, and web captures appear here.</p>';
  } else if (tab === 'permissions') {
    const botPerms = bot.permissions || {};
    const conns = getAllWorkspaceConnectors(state);
    const rowsHtml = conns
      .map((c) => {
        const isWrite = botPerms[c.id] === 'write' || botPerms[c.id] === true;
        const connected = c.status === 'connected' || (c.id === 'ssh' && (state.ssh_servers || []).length > 0);
        return `<div class="bot-perm-row">
          <div style="display:flex;align-items:center;gap:9px;min-width:0">
            <span class="brand-logo-box sm">${brandLogo(c.id, 17)}</span>
            <div style="min-width:0">
              <div style="font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(c.name)}</div>
              <div class="bot-perm-badge ${isWrite ? 'write' : ''}">
                <span class="status-dot ${connected ? 'online' : ''}" style="margin:0;width:6px;height:6px"></span>
                <span>${isWrite ? 'Read & Write' : 'Read-only'}</span>
              </div>
            </div>
          </div>
          <button type="button" class="ios-switch ${isWrite ? 'on' : ''}" data-bot-perm-id="${esc(bot.id)}" data-bot-perm-key="${esc(c.id)}" aria-label="Toggle write access for ${esc(c.name)}"></button>
        </div>`;
      })
      .join('');
    body = `<p style="font-size:12px;color:var(--text-secondary);margin:0 0 10px;line-height:1.45">Connected apps default to <strong>Read-only</strong>. Turn a switch ON to let this bot write, send, edit, or push.</p>
      ${rowsHtml}`;
  } else {
    body = `${renderAvatarPicker(bot.color, bot.shape, bot.id)}
      <form id="inspectorForm" style="margin-top:8px">
        <div class="field"><label>Name</label><input name="name" value="${esc(bot.name)}"></div>
        <div class="field"><label>Role</label><input name="role" value="${esc(bot.role)}"></div>
        <div class="field"><label>Goal / Objective</label><input name="goal" value="${esc(bot.goal || '')}" placeholder="e.g. Summarize priority Gmail & Calendar every day at 08:00"></div>
        <div class="field"><label>Instructions</label><textarea name="instructions" rows="4">${esc(bot.instructions)}</textarea></div>
        <div class="field"><label>Memory</label><textarea name="memory" rows="3">${esc(bot.memory)}</textarea></div>
        <button type="submit" class="btn-primary" style="width:100%">Save changes</button>
      </form>`;
  }

  return `<div class="modal-head">
      <span style="font-size:13px;font-weight:600;color:var(--text-muted)">Inspector</span>
      <button type="button" class="icon-btn" id="btnCloseInspector">${icon('close', 16)}</button>
    </div>
    <div class="avatar-hero-preview">
      ${avatarHtml(bot, 68, Boolean(bot.is_starred))}
      <div style="font-weight:700;font-size:16px">${esc(bot.name)}</div>
      <div style="font-size:12.5px;color:var(--text-muted)">${esc(bot.role)}</div>
    </div>
    <div class="tabs" style="justify-content:center">
      <button type="button" class="tab-btn ${tab === 'activity' ? 'active' : ''}" data-insp-tab="activity">Activity</button>
      <button type="button" class="tab-btn ${tab === 'library' ? 'active' : ''}" data-insp-tab="library">Library</button>
      <button type="button" class="tab-btn ${tab === 'permissions' ? 'active' : ''}" data-insp-tab="permissions">Permissions</button>
      <button type="button" class="tab-btn ${tab === 'customize' ? 'active' : ''}" data-insp-tab="customize">Customize</button>
    </div>
    ${body}`;
}

export function renderCreateModal(state, mode = 'bot', draft = { color: '#8b5cf6', shape: 'cloud' }) {
  const sectionOpts = state.sections.map((s) => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join('');
  const botChecks = state.bots
    .filter((b) => !b.ephemeral)
    .map(
      (b) => `<label style="display:flex;align-items:center;gap:8px;padding:7px 10px;border-radius:11px;background:var(--bg-card);cursor:pointer">
        <input type="checkbox" name="member_ids" value="${esc(b.id)}">
        ${avatarHtml(b, 26, false)}
        <span style="font-weight:500">${esc(b.name)}</span>
      </label>`
    )
    .join('');
  return `<div class="modal-head">
      <h2>Create</h2>
      <button type="button" class="icon-btn" data-close-modal>${icon('close', 16)}</button>
    </div>
    <div class="tabs">
      <button type="button" class="tab-btn ${mode === 'bot' ? 'active' : ''}" data-create-tab="bot">New Bot</button>
      <button type="button" class="tab-btn ${mode === 'team' ? 'active' : ''}" data-create-tab="team">Dream Team</button>
      <button type="button" class="tab-btn ${mode === 'section' ? 'active' : ''}" data-create-tab="section">New Section</button>
    </div>
    ${
      mode === 'bot'
        ? `<form id="createBotForm">
            <div class="avatar-hero-preview">${avatarHtml({ id: 'new_bot', color: draft.color, shape: draft.shape }, 72, false)}</div>
            ${renderAvatarPicker(draft.color, draft.shape, '')}
            <input type="hidden" name="color" value="${esc(draft.color)}">
            <input type="hidden" name="shape" value="${esc(draft.shape)}">
            <div class="row-grid">
              <div class="field"><label>Name</label><input name="name" placeholder="e.g. Elena - Research" required></div>
              <div class="field"><label>Role</label><input name="role" placeholder="e.g. Research Analyst" required></div>
            </div>
            <div class="field"><label>Goal / Objective</label><input name="goal" placeholder="e.g. Monitor Gmail VIPs & send 08:00 brief"></div>
            <div class="field"><label>Section</label><select name="section_id">${sectionOpts}</select></div>
            <div class="field"><label>Instructions</label><textarea name="instructions" rows="3" placeholder="How should this bot work?"></textarea></div>
            <button type="submit" class="btn-primary" style="width:100%">Create Bot</button>
          </form>`
        : mode === 'team'
        ? `<form id="createTeamForm">
            <div class="field"><label>Team Name</label><input name="name" placeholder="e.g. Launch Squad" required></div>
            <div class="field"><label>Description</label><input name="description" placeholder="What does this team collaborate on?"></div>
            <div class="field"><label>Members</label><div style="display:flex;flex-direction:column;gap:6px">${botChecks}</div></div>
            <button type="submit" class="btn-primary" style="width:100%">Create Dream Team</button>
          </form>`
        : `<form id="createSectionForm">
            <div class="field"><label>Section Name</label><input name="name" placeholder="e.g. Client Ops" required></div>
            <button type="submit" class="btn-primary" style="width:100%">Create Section</button>
          </form>`
    }`;
}

export function renderArtifactsPopover(state, activeRoom, showAll = false) {
  const all = (state?.artifacts || []).filter(
    (a) => !activeRoom || (a.room_type === activeRoom.type && a.room_id === activeRoom.id)
  );
  const list = all.length ? all : (state?.artifacts || []);
  const visible = showAll ? list : list.slice(0, 4);
  const rows = visible
    .map(
      (a) => `<button type="button" class="artifacts-pop-item" data-open-artifact="${esc(a.id)}">
        <span style="color:var(--text-muted);flex-shrink:0;display:inline-flex">${icon('file', 16)}</span>
        <span>${esc(a.title || a.filename || 'Document')}</span>
      </button>`
    )
    .join('');
  return `<div class="artifacts-pop-head">
      <span>Artifacts</span>
      <span class="art-count-pill" style="margin:0">${list.length}</span>
    </div>
    <div class="artifacts-pop-list">${rows || '<div style="font-size:12.5px;color:var(--text-muted);padding:4px 2px">No artifacts yet.</div>'}</div>
    ${!showAll && list.length > 4 ? `<button type="button" class="artifacts-pop-more" id="btnSeeAllArtifacts">See all (${list.length})</button>` : ''}`;
}

export function renderSettingsShell(state, tab = 'general', museInfo = null, marketData = null, marketPreview = null, sessions = [], catalogData = null, catalogCat = 'All', catalogQuery = '') {
  const navItems = [
    ['general', 'settings', 'General'],
    ['connectors', 'plug', 'Connectors'],
    ['marketplace', 'store', 'Marketplace'],
    ['limits', 'chart', 'Usage & Limits'],
  ];
  const navHtml = navItems
    .map(
      ([id, ico, label]) => `<button type="button" class="settings-nav-btn ${tab === id ? 'active' : ''}" data-apps-tab="${id}">
        ${icon(ico, 15)}<span>${label}</span>
      </button>`
    )
    .join('');

  let pane = '';
  if (tab === 'general') pane = renderGeneralPane(state, sessions);
  else if (tab === 'muse') pane = renderMusePane(state, museInfo);
  else if (tab === 'connectors') pane = renderConnectorsPane(state, catalogData, catalogCat, catalogQuery);
  else if (tab === 'marketplace') pane = renderMarketplacePane(marketData, marketPreview);
  else if (tab === 'limits') pane = renderLimitsPane(state);
  else if (tab === 'hosting') pane = renderHostingPane(state);
  else if (tab === 'ssh') pane = renderSshPane(state);
  else pane = renderArtifactsPane(state);

  return `<div class="settings-shell">
    <nav class="settings-nav" aria-label="Settings navigation">
      <div class="settings-nav-title">Monobot</div>
      ${navHtml}
    </nav>
    <div class="settings-pane">
      <div style="display:flex;justify-content:flex-end;margin-bottom:-28px;position:relative;z-index:2">
        <button type="button" class="icon-btn" data-close-modal aria-label="Close">${icon('close', 16)}</button>
      </div>
      ${pane}
    </div>
  </div>`;
}

function renderGeneralPane(state, sessions) {
  const theme = state.settings.theme || 'light';
  const sortedSess = [...sessions].sort((a, b) => Number(Boolean(b.is_current)) - Number(Boolean(a.is_current)));
  const fmtDate = (iso) => {
    try {
      return new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    } catch { return iso; }
  };
  const sessHtml = sortedSess.length
    ? sortedSess
        .slice(0, 5)
        .map(
          (s) => `<div style="display:flex;justify-content:space-between;align-items:center;padding:8px 0;border-top:1px solid var(--border)">
            <div style="font-size:13px">
              <strong>${esc(s.device === 'owner' ? 'Web Browser' : s.device)}</strong>
              ${s.is_current ? '<span style="color:var(--accent-green);font-size:12px;margin-left:6px">● This device</span>' : ''}
              <div style="font-size:11.5px;color:var(--text-muted)">${esc(fmtDate(s.created_at))}</div>
            </div>
            ${!s.is_current ? `<button type="button" class="btn-secondary" style="padding:4px 10px;font-size:11.5px" data-revoke-session="${esc(s.id)}">Revoke</button>` : ''}
          </div>`
        )
        .join('')
    : '<div style="font-size:12.5px;color:var(--text-muted)">Active session</div>';

  const museOnline = Boolean(state.muse?.connected);
  return `<h2>General</h2>
    <p class="settings-lead">Workspace appearance, Muse brain status, memory, and device security.</p>
    <div class="card-box" style="display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:14px;padding:12px 16px">
      <div style="display:flex;align-items:center;gap:10px">
        <span class="brand-logo-box sm">${brandLogo('muse', 18)}</span>
        <div>
          <div style="font-weight:600;font-size:13.5px;display:flex;align-items:center;gap:6px">
            <span>Muse Brain</span>
            <span class="delegation-pill ${museOnline ? 'done' : ''}" style="font-size:10.5px;padding:1px 7px;white-space:nowrap">${museOnline ? 'Connected' : 'Waiting'}</span>
          </div>
          <div style="font-size:12px;color:var(--text-muted)">${museOnline ? 'Instant SignalBus sync active. Server & SSH credentials are handled automatically in chat.' : 'Link your Muse account in 30 seconds.'}</div>
        </div>
      </div>
      <button type="button" class="btn-secondary" style="padding:6px 12px;font-size:12.5px" data-apps-tab="muse">${museOnline ? 'Settings' : 'Connect'}</button>
    </div>
    <div class="field"><label>Theme</label>
      <div class="theme-grid">
        <button type="button" class="theme-card ${theme === 'light' ? 'active' : ''}" data-set-theme="light">
          <div class="theme-preview tp-light"><div class="tp-side"></div><div class="tp-main"></div></div>
          Light
        </button>
        <button type="button" class="theme-card ${theme === 'dark' ? 'active' : ''}" data-set-theme="dark">
          <div class="theme-preview tp-dark"><div class="tp-side"></div><div class="tp-main"></div></div>
          Dark
        </button>
        <button type="button" class="theme-card ${theme === 'system' ? 'active' : ''}" data-set-theme="system">
          <div class="theme-preview tp-sys"><div class="tp-side"></div><div class="tp-main"></div></div>
          System
        </button>
      </div>
    </div>
    <div class="card-box" style="display:flex;justify-content:space-between;align-items:center;gap:12px">
      <div><strong>Mobile App (PWA)</strong><div style="font-size:12px;color:var(--text-muted)">Scan QR code to install on iOS or Android (no App Store required).</div></div>
      <button type="button" class="btn-secondary" id="btnOpenPairFromSettings">Pair Phone</button>
    </div>
    <div class="card-box" style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
      <div>
        <strong>Mobile Push Notifications</strong>
        <div style="font-size:12px;color:var(--text-muted)">Get instant iPhone/Android alerts when Muse replies or asks approval (iOS: Add to Home Screen first).</div>
      </div>
      <div style="display:flex;gap:8px">
        <button type="button" class="btn-primary" id="btnEnablePush">Enable Push</button>
        <button type="button" class="btn-secondary" id="btnTestPush">Test</button>
      </div>
    </div>
    <form id="workspaceMemoryForm" class="card-box">
      <div style="font-weight:700;margin-bottom:4px">Shared Workspace Memory</div>
      <div style="font-size:12px;color:var(--text-muted);margin-bottom:8px">Global context (company, stack, currency, rules) shared automatically with every bot.</div>
      <div class="field" style="margin-bottom:8px"><textarea name="workspace_memory" rows="3" placeholder="e.g. Base currency USD, timezone UTC, primary email you@domain.com...">${esc(state.settings.workspace_memory || '')}</textarea></div>
      <button type="submit" class="btn-secondary">Save Memory</button>
    </form>
    <form id="quietHoursForm" class="card-box">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
        <div>
          <div style="font-weight:700">Quiet Hours (Do Not Disturb)</div>
          <div style="font-size:12px;color:var(--text-muted)">Defer non-urgent routine alerts during sleep hours (Europe/Madrid).</div>
        </div>
        <input type="checkbox" name="quiet_hours_enabled" ${state.settings.quiet_hours_enabled ? 'checked' : ''} style="width:18px;height:18px;cursor:pointer">
      </div>
      <div class="row-grid" style="margin-bottom:8px">
        <div class="field"><label>Start</label><input type="time" name="quiet_start" value="${esc(state.settings.quiet_start || '23:00')}"></div>
        <div class="field"><label>End</label><input type="time" name="quiet_end" value="${esc(state.settings.quiet_end || '07:30')}"></div>
      </div>
      <button type="submit" class="btn-secondary">Save Quiet Hours</button>
    </form>
    <form id="changePasswordForm" class="card-box">
      <div style="font-weight:700;margin-bottom:8px">Change Password</div>
      <div class="row-grid">
        <div class="field"><label>Current password</label><input type="password" name="current_password" required></div>
        <div class="field"><label>New password (6+ chars)</label><input type="password" name="new_password" minlength="6" required></div>
      </div>
      <button type="submit" class="btn-secondary">Update Password</button>
    </form>
    <div class="card-box">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:8px">
        <div style="font-weight:700">Active Sessions <span style="font-weight:500;color:var(--text-muted);font-size:12.5px">(${sortedSess.length})</span></div>
        ${sortedSess.length > 1 ? '<button type="button" class="btn-secondary" style="padding:4px 10px;font-size:11.5px" id="btnRevokeOtherSessions">Sign out other devices</button>' : ''}
      </div>
      ${sessHtml}
    </div>
    <div style="display:flex;justify-content:flex-end;margin-top:16px">
      <button type="button" class="btn-secondary" id="btnLogout" style="color:var(--accent-red)">Sign out</button>
    </div>`;
}

function renderMusePane(state, info) {
  const connected = Boolean(state.muse.connected);
  const pollAge = state.muse.poll_age_seconds;
  const autoSync = connected && pollAge != null && pollAge <= 60;
  const base = info?.base_url || state.network.public_url || '';
  const isHttps = Boolean(info?.is_https || base.startsWith('https://'));
  const promptText = info?.prompt || 'Loading...';

  return `<h2>Muse Setup</h2>
    <p class="settings-lead">Link your Muse account (<a href="https://muse.ai/" target="_blank" rel="noopener">muse.ai</a>) with sub-second <code>/api/muse/next</code> wakeup.</p>

    <div class="wizard-step">
      <div class="wizard-num">1</div>
      <div class="wizard-body">
        <h3>Public HTTPS URL</h3>
        <p>${isHttps ? `Reachable at <code>${esc(base)}</code>.` : 'Muse needs an HTTPS URL. Deploy 24/7 or start a temporary link below for testing.'}</p>
        ${
          state.network.public_url
            ? `<button type="button" class="btn-secondary" id="btnStopTunnel">Stop temporary tunnel</button>`
            : `<div style="display:flex;gap:8px;flex-wrap:wrap">
                <button type="button" class="btn-primary" id="btnStartTunnel">Start Temporary HTTPS Link</button>
                <button type="button" class="btn-secondary" data-apps-tab="hosting">Deploy 24/7 / Wake</button>
              </div>`
        }
      </div>
    </div>

    <div class="wizard-step">
      <div class="wizard-num">2</div>
      <div class="wizard-body">
        <h3>Paste the secret-free prompt into Muse</h3>
        <p>Paste the secret-free prompt into Muse. When Muse opens its secure credential form, paste your <code>X-API-Key</code> there (never in chat) to activate <code>monobot-signal-sync</code>.</p>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px">
          <button type="button" class="btn-primary" id="btnCopyMusePrompt">Copy Muse Prompt</button>
          <button type="button" class="btn-secondary" id="btnCopyMuseKey">Copy X-API-Key</button>
          <button type="button" class="btn-secondary" id="btnRotateMuseKey">Rotate Key</button>
          <a class="btn-secondary" style="text-decoration:none;display:inline-flex;align-items:center;gap:5px" href="https://muse.ai/" target="_blank" rel="noopener">Open Muse ${icon('external', 13)}</a>
        </div>
        <details>
          <summary style="font-size:12px;color:var(--text-muted);cursor:pointer">Preview prompt text</summary>
          <textarea id="musePromptBox" rows="8" readonly style="width:100%;margin-top:8px;font-family:var(--mono);font-size:11px;background:var(--bg-canvas);border:1px solid var(--border);border-radius:10px;padding:8px">${esc(promptText)}</textarea>
        </details>
      </div>
    </div>

    <div class="wizard-step">
      <div class="wizard-num">3</div>
      <div class="wizard-body">
        <h3>Verify live connection</h3>
        ${
          autoSync
            ? `<p><span class="status-dot online"></span><strong>Auto-Sync Active</strong> · Trigger polling ${pollAge}s ago</p>`
            : connected
              ? `<p><span class="status-dot" style="background:#f59e0b"></span><strong>Connected (auto-trigger paused)</strong>${state.muse.last_seen ? ` · Last seen ${esc(state.muse.last_seen)}` : ''} — Ensure <code>monobot-signal-sync</code> is active in Muse.</p>`
              : `<p><span class="status-dot"></span><strong>Waiting for Muse...</strong></p>`
        }
        <button type="button" class="btn-secondary" id="btnMusePing">Send test ping to Muse</button>
      </div>
    </div>`;
}

export function connectorIconName(id) {
  const map = {
    gmail: 'mail',
    outlook: 'mail',
    gcal: 'calendar',
    github: 'code',
    slack: 'hash',
    notion: 'book',
    ssh: 'server',
    muse: 'brain',
  };
  return map[id] || 'plug';
}

export function renderPolicyToggle(connectorId, policy) {
  const norm = policy === 'allow' ? 'allow' : 'ask';
  return `<div class="seg-toggle" role="group" aria-label="Permission mode">
    <button type="button" class="seg-btn ${norm === 'ask' ? 'active' : ''}" data-set-policy-id="${esc(connectorId)}" data-set-policy-val="ask">${icon('shield', 11)}<span>Ask</span></button>
    <button type="button" class="seg-btn allow ${norm === 'allow' ? 'active' : ''}" data-set-policy-id="${esc(connectorId)}" data-set-policy-val="allow">${icon('zap', 11)}<span>Allow</span></button>
  </div>`;
}

export function renderComposerPermsButton(state) {
  const mode = state?.settings?.chat_permission_mode === 'allow' ? 'allow' : 'ask';
  if (mode === 'allow') {
    return `${icon('zap', 13)}<span>Allow</span>${icon('chevronDown', 12)}`;
  }
  return `${icon('lock', 13)}<span>Ask</span>${icon('chevronDown', 12)}`;
}

export function renderComposerPermsMenu(state) {
  const mode = state?.settings?.chat_permission_mode === 'allow' ? 'allow' : 'ask';
  return `<div class="cperm-head">Chat Permissions</div>
    <button type="button" class="cperm-item ${mode === 'ask' ? 'active' : ''}" data-set-chat-perm="ask" role="menuitemradio" aria-checked="${mode === 'ask'}">
      <div class="cperm-item-left">
        <span class="cperm-item-ico">${icon('lock', 15)}</span>
        <div>
          <div class="cperm-item-title">Ask</div>
          <div class="cperm-item-desc">Auto-run reads; ask once before sending emails, SSH commands, or creating bots.</div>
        </div>
      </div>
      ${mode === 'ask' ? `<span class="cperm-check">${icon('check', 15)}</span>` : ''}
    </button>
    <button type="button" class="cperm-item allow ${mode === 'allow' ? 'active' : ''}" data-set-chat-perm="allow" role="menuitemradio" aria-checked="${mode === 'allow'}">
      <div class="cperm-item-left">
        <span class="cperm-item-ico">${icon('zap', 15)}</span>
        <div>
          <div class="cperm-item-title">Allow</div>
          <div class="cperm-item-desc">Run everything autonomously, except connectors set to Ask and Vault payments.</div>
        </div>
      </div>
      ${mode === 'allow' ? `<span class="cperm-check">${icon('check', 15)}</span>` : ''}
    </button>
    <div class="cperm-foot">
      <span>Cards always confirm in Muse Vault</span>
      <button type="button" class="cperm-foot-link" data-apps-tab="connectors">Connectors →</button>
    </div>`;
}

export function renderCatalogCards(items, state) {
  const connectedSlugs = new Set((state.connectors || []).filter((c) => c.status === 'connected').map((c) => c.id));
  return (items || [])
    .map((app) => {
      const normId = app.slug === 'googlecalendar' ? 'gcal' : app.slug;
      const isConn = connectedSlugs.has(normId) || connectedSlugs.has(app.slug);
      return `<div class="appstore-card">
        <div class="appstore-card-top">
          <span class="brand-logo-box"><img class="appstore-logo" src="${esc(app.logo || `https://logos.composio.dev/api/${app.slug}`)}" alt="${esc(app.name)}" loading="lazy" onerror="this.style.display='none'"></span>
          <div style="min-width:0;flex:1">
            <div style="font-weight:600;font-size:14px;color:var(--text-primary);white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(app.name)}</div>
            <div class="appstore-desc">${esc(app.description)}</div>
            <div style="font-size:11.5px;color:var(--text-muted);margin-top:3px">Connector · ${esc(app.category)}</div>
          </div>
        </div>
        ${
          isConn
            ? `<span class="delegation-pill done" style="font-size:11.5px;padding:4px 10px">${icon('check', 11)} Connected</span>`
            : `<button type="button" class="conn-plus-btn" data-oauth-connect="${esc(app.slug)}" title="Connect ${esc(app.name)} with OAuth" aria-label="Connect ${esc(app.name)}">${icon('plus', 16)}</button>`
        }
      </div>`;
    })
    .join('');
}

function renderConnectorsPane(state, catalogData = null, catalogCat = 'All', catalogQuery = '') {
  const hubActive = Boolean(state.oauth_hub?.configured);
  const connectedBuiltIns = (state.connectors || []).filter(
    (c) => c.id !== 'muse' && c.id !== 'ssh' && c.status === 'connected'
  );
  const connectedRows = connectedBuiltIns
    .map((c) => {
      const policy = c.policy || 'ask';
      return `<div class="appstore-card">
        <div class="appstore-card-top">
          <span class="brand-logo-box">${brandLogo(c.id, 22)}</span>
          <div style="min-width:0;flex:1">
            <div style="font-weight:600;font-size:14px;display:flex;align-items:center;gap:6px;flex-wrap:wrap">
              <span style="white-space:nowrap">${esc(c.name)}</span>
              <span class="delegation-pill done" style="font-size:10.5px;padding:1px 7px;white-space:nowrap">${icon('check', 10)} Connected</span>
            </div>
            <div class="appstore-desc">${esc(c.description)}</div>
          </div>
        </div>
        <div style="display:flex;align-items:center;gap:8px;flex-shrink:0">
          ${renderPolicyToggle(c.id, policy)}
          <button type="button" class="icon-btn" data-oauth-connect="${esc(c.id)}" title="Reconnect OAuth" aria-label="Reconnect ${esc(c.name)}">${icon('refresh', 14)}</button>
        </div>
      </div>`;
    })
    .join('');

  const customList = (state.custom_connectors || []).length
    ? (state.custom_connectors || [])
        .map(
          (mc) => `<div class="card-box" style="display:flex;justify-content:space-between;align-items:center;gap:10px">
            <div style="min-width:0">
              <div style="font-weight:600;font-size:13px">${esc(mc.name)} <span class="delegation-pill" style="margin-left:4px">${esc(mc.kind.toUpperCase())}</span></div>
              <div style="font-size:11.5px;color:var(--text-muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(mc.url)} · Policy: ${esc(mc.policy)}${mc.has_auth ? ' · Auth saved' : ''}</div>
            </div>
            <button type="button" class="btn-secondary" data-delete-custom-conn="${esc(mc.id)}">Delete</button>
          </div>`
        )
        .join('')
    : '<p style="font-size:12.5px;color:var(--text-muted);margin:0 0 10px">No custom MCP servers or external APIs registered yet.</p>';

  const hubCard = hubActive
    ? `<div class="card-box" style="margin-bottom:14px;padding:12px 16px;border-color:rgba(22,163,74,0.32)">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
          <div style="display:flex;align-items:center;gap:8px">
            <span class="status-dot online" style="margin:0"></span>
            <span style="font-weight:600;font-size:13.5px;color:var(--accent-green)">1-Click OAuth Active</span>
            <span style="font-size:12.5px;color:var(--text-muted)">(${esc(state.oauth_hub.hint || 'linked')} · 1,500+ OAuth apps)</span>
          </div>
          <div style="display:flex;gap:8px;align-items:center">
            <button type="button" class="icon-btn" id="btnComposioHelp" title="How to get your Composio API key (10s video)" aria-label="Composio API Key Tutorial">${icon('help', 15)}</button>
            <button type="button" class="btn-secondary" style="padding:6px 12px;font-size:12.5px" id="btnSyncOAuth">Sync</button>
            <button type="button" class="btn-secondary" style="padding:6px 12px;font-size:12.5px" id="btnClearOAuthHub">Disconnect</button>
          </div>
        </div>
      </div>`
    : `<form id="oauthHubForm" class="card-box" style="margin-bottom:14px;padding:16px 18px">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px">
          <div style="font-weight:700;font-size:14px;display:flex;align-items:center;gap:6px">${icon('zap', 15)}<span>1-Click OAuth Hub (Free · 100k/mo · Zero Per-App API Keys)</span></div>
          <div style="display:flex;align-items:center;gap:8px">
            <button type="button" class="icon-btn" id="btnComposioHelp" title="How to get your Composio API key (10s video)" aria-label="Composio API Key Tutorial">${icon('help', 15)}</button>
            <a href="https://platform.composio.dev/" target="_blank" rel="noopener" style="font-size:12px;color:var(--text-secondary)">Get Project API Key (30s) ${icon('external', 11)}</a>
          </div>
        </div>
        <div style="font-size:12.5px;color:var(--text-muted);margin-bottom:10px">Paste 1 free Composio Project API key to unlock 1-click OAuth login for 1,500+ apps directly inside Monobot.</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <input name="api_key" type="password" placeholder="ak_... (Composio API key)" required style="flex:1;min-width:220px;padding:9px 12px;border-radius:10px;border:1px solid var(--border-strong);background:var(--bg-input);color:var(--text-primary);font-size:13.5px">
          <button type="submit" class="btn-primary">Enable 1-Click OAuth</button>
        </div>
      </form>`;

  const cats = ['All', 'Dev', 'Email & Comms', 'CRM & Sales', 'Docs & Storage', 'Finance', 'Productivity'];
  const catPills = cats
    .map((ct) => `<button type="button" class="cat-pill ${catalogCat === ct ? 'active' : ''}" data-cat-filter="${esc(ct)}">${esc(ct)}</button>`)
    .join('');
  const catalogItems = renderCatalogCards(catalogData?.items || [], state);

  return `<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap;margin-bottom:14px">
      <div>
        <h2>Connectors</h2>
        <p class="settings-lead" style="margin-bottom:0">Search &amp; connect 1,500+ OAuth apps in 1 click. Governed by <strong>Chat × Connector × Bot Read/Write</strong>.</p>
      </div>
      <div style="display:flex;gap:6px;align-items:center">
        <button type="button" class="perms-bulk-btn" data-policy-all="ask">${icon('lock', 11)}<span>All Ask</span></button>
        <button type="button" class="perms-bulk-btn" data-policy-all="allow">${icon('zap', 11)}<span>All Allow</span></button>
        <button type="button" class="btn-secondary" style="padding:6px 12px;font-size:12.5px" id="btnVerifyConnectors">Verify</button>
      </div>
    </div>
    ${hubCard}
    <div style="display:flex;gap:10px;align-items:center">
      <input id="catalogSearch" type="search" value="${esc(catalogQuery)}" placeholder="Search 1,500+ connectors (Gmail, GitHub, Calendar, Linear, Notion, Stripe)..." style="flex:1;padding:10px 14px;border-radius:12px;border:1px solid var(--border-strong);background:var(--bg-input);color:var(--text-primary);font-size:13.5px">
      ${hubActive ? `<button type="button" class="btn-secondary" id="btnRefreshCatalog">Refresh</button>` : ''}
    </div>
    <div class="appstore-cats">${catPills}</div>
    ${
      connectedBuiltIns.length
        ? `<div class="conn-sec-head"><span>Connected (${connectedBuiltIns.length})</span><span style="font-weight:500;color:var(--text-muted)">Toggle Ask / Allow per app</span></div>
           <div class="appstore-grid" style="margin-bottom:14px">${connectedRows}</div>`
        : ''
    }
    <div class="conn-sec-head"><span>${catalogData?.source === 'composio_live' ? 'Most used &amp; Directory (1,500+)' : 'Directory · 1,500+ Connectors'}</span><span style="font-weight:500;color:var(--text-muted)">Click + for 1-click OAuth</span></div>
    <div class="appstore-grid" id="catalogGrid">${catalogItems || '<p style="font-size:13px;color:var(--text-muted)">No apps match your search.</p>'}</div>
    <div class="card-box" style="margin-top:14px">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap">
        <div style="flex:1;min-width:240px">
          <div style="font-weight:700;display:flex;align-items:center;gap:6px;margin-bottom:8px">${icon('shield', 14)}<span>Muse Vault &amp; Sentinel Execution Tiers</span></div>
          <div style="display:flex;flex-direction:column;gap:6px;font-size:12px;color:var(--text-secondary);line-height:1.45">
            <div><strong style="color:var(--text-primary)">1. Reads, Calendar &amp; VM Logins:</strong> Automatic via Muse Secure VM + Vault surrogate tokens (zero credentials on Monobot).</div>
            <div><strong style="color:var(--text-primary)">2. Approved Emails (1-click in Monobot):</strong> Sent via Muse's official Gmail connector. Tip: set Gmail Send to <strong>Always Allow</strong> once in <code>muse.ai → Settings → Connectors</code> so approved drafts send automatically without leaving Monobot.</div>
            <div><strong style="color:var(--text-primary)">3. Purchases &amp; Card Payments:</strong> Protected by <strong>Muse Vault</strong>. Approving a purchase in Monobot primes Muse's shared brain and gives a 1-click <strong>Confirm &amp; Pay in Muse Vault →</strong> button with a pre-built authorization prompt.</div>
          </div>
        </div>
        <div style="display:flex;flex-direction:column;gap:6px;flex-shrink:0">
          <a class="btn-primary" style="text-decoration:none;text-align:center" href="https://muse.ai/" target="_blank" rel="noopener">Open Muse Vault ${icon('external', 12)}</a>
          <a class="btn-secondary" style="text-decoration:none;text-align:center" href="https://muse.ai/" target="_blank" rel="noopener">Configure Connector Policies ${icon('external', 12)}</a>
        </div>
      </div>
    </div>
    <details class="card-box" style="margin-top:14px">
      <summary style="cursor:pointer;font-weight:700;font-size:14px;list-style:none;display:flex;align-items:center;justify-content:space-between">
        <span>Advanced · Custom MCP Servers &amp; Inbound Webhooks</span>
        <span style="font-size:12px;font-weight:500;color:var(--text-muted)">Developer tools</span>
      </summary>
      <div style="margin-top:14px">
        <h3 style="margin:0 0 6px;font-size:14.5px">Custom MCP &amp; External APIs</h3>
        <p class="settings-lead" style="margin-bottom:10px">Plug in remote MCP servers, REST APIs, or webhooks for developers. Auth headers are stored locally and never exposed to chat.</p>
        ${customList}
        <form id="addCustomConnectorForm" class="card-box" autocomplete="off">
          <div class="row-grid">
            <div class="field"><label>Name</label><input name="name" autocomplete="off" placeholder="e.g. Linear MCP" required></div>
            <div class="field"><label>Type</label><select name="kind"><option value="mcp">MCP Server</option><option value="api">REST API</option><option value="webhook">Webhook</option></select></div>
          </div>
          <div class="field"><label>Public HTTPS URL</label><input name="url" type="url" autocomplete="off" placeholder="https://mcp.example.com/sse" required></div>
          <div class="row-grid">
            <div class="field"><label>Auth Header (optional)</label><input name="auth_header" type="password" autocomplete="new-password" placeholder="Bearer ..."></div>
            <div class="field"><label>Default Policy</label><select name="policy"><option value="ask">Ask before running</option><option value="allow">Allow</option><option value="block">Block</option></select></div>
          </div>
          <button type="submit" class="btn-primary">Add Custom Connector</button>
        </form>
        <h3 style="margin:18px 0 6px;font-size:14.5px">Inbound Webhooks (GitHub / Stripe / n8n)</h3>
        <p class="settings-lead" style="margin-bottom:10px">Trigger any bot instantly when external apps fire HTTP POST events with <code>X-Webhook-Secret</code>.</p>
        ${
          (state.webhooks || []).length
            ? (state.webhooks || [])
                .map((w) => {
                  const botName = state.bots.find((b) => b.id === w.bot_id)?.name || w.bot_id;
                  return `<div class="card-box" style="display:flex;justify-content:space-between;align-items:center;gap:10px">
                    <div style="min-width:0">
                      <div style="font-weight:600;font-size:13px">${esc(w.name)} · <span style="color:var(--text-muted)">${esc(botName)}</span></div>
                      <div style="font-size:11.5px;color:var(--text-muted)"><code>/api/hooks/${esc(w.id)}</code> · Secret: <code>${esc(w.secret_preview)}</code> · Triggers: ${w.trigger_count || 0}</div>
                    </div>
                    <button type="button" class="btn-secondary" data-delete-webhook="${esc(w.id)}">Delete</button>
                  </div>`;
                })
                .join('')
            : '<p style="font-size:12.5px;color:var(--text-muted);margin:0 0 10px">No inbound webhooks created yet.</p>'
        }
        <div id="newWebhookResult" class="card-box" hidden style="border-color:var(--accent-green)"></div>
        <form id="addWebhookForm" class="card-box" autocomplete="off">
          <div class="row-grid" style="margin-bottom:8px">
            <div class="field"><label>Webhook Name</label><input name="name" autocomplete="off" placeholder="e.g. GitHub PR Alerts" required></div>
            <div class="field"><label>Target Bot</label><select name="bot_id">${state.bots.filter((b) => !b.ephemeral).map((b) => `<option value="${esc(b.id)}">${esc(b.name)}</option>`).join('')}</select></div>
          </div>
          <button type="submit" class="btn-primary">Create Webhook</button>
        </form>
      </div>
    </details>`;
}

function renderHostingPane(state) {
  return `<h2>24/7 Web & Wake-on-Demand</h2>
    <p class="settings-lead">Sleep at €0 when idle and wake automatically on request, or stay 24/7 online from any phone. Zero Cloudflare account & zero domain required.</p>
    <div class="card-box">
      <div style="font-weight:700;margin-bottom:4px">Option A · Wake-on-Demand Cloud (Fly.io / Render / Railway)</div>
      <div style="font-size:12.5px;color:var(--text-secondary)"><code>fly.toml</code> uses <code>auto_stop_machines = "suspend"</code> &amp; <code>min_machines_running = 0</code> (sleeps at €0, wakes in &lt; 300 ms). <code>render.yaml</code> &amp; <code>railway.json</code> are also ready for 1-click HTTPS.</div>
    </div>
    <div class="card-box">
      <div style="font-weight:700;margin-bottom:4px">Option B · Any VPS 24/7 (Oracle Free Tier, Hetzner, DO)</div>
      <div style="font-size:12.5px;color:var(--text-secondary)">Add your VPS in <strong>SSH Servers</strong> and click <strong>Deploy 24/7</strong>. Installs <code>systemd</code> + <strong>Caddy</strong> with automatic Let's Encrypt HTTPS on <code>https://&lt;your-ip&gt;.sslip.io</code>.</div>
      <div style="margin-top:8px"><button type="button" class="btn-secondary" data-apps-tab="ssh">Open SSH Servers</button></div>
    </div>
    <div class="card-box">
      <div style="font-weight:700;margin-bottom:4px">Option C · Temporary Testing Link</div>
      <div style="font-size:12.5px;color:var(--text-secondary)">${state.network.public_url ? `Active: <code>${esc(state.network.public_url)}</code>` : `Local LAN: <code>${esc(state.network.lan_url)}</code>`}</div>
      <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap">
        ${state.network.public_url ? `<button type="button" class="btn-secondary" id="btnStopTunnel">Stop tunnel</button>` : `<button type="button" class="btn-secondary" id="btnStartTunnel">Start Temporary HTTPS</button>`}
        <button type="button" class="btn-primary" id="btnOpenPairFromSettings">Pair Phone (QR)</button>
      </div>
    </div>`;
}

function renderSshPane(state) {
  const list = state.ssh_servers.length
    ? state.ssh_servers
        .map((s) => {
          const dot = s.last_status === 'online' ? 'online' : s.last_status === 'offline' ? 'offline' : '';
          const v = s.last_vitals || {};
          const vitalsLine = v.host
            ? `<div style="font-size:11.5px;color:var(--text-muted);margin-top:6px">
                ${esc(v.os || '')} · Up: ${esc(v.up || '-')} · Load: ${esc(v.load || '-')} · RAM: ${esc(v.mem || '-')} · Disk: ${esc(v.disk || '-')}
              </div>`
            : '';
          return `<div class="card-box">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
              <div>
                <span class="status-dot ${dot}"></span><strong>${esc(s.alias)}</strong>
                <div style="font-size:12px;color:var(--text-muted)"><code>${esc(s.username)}@${esc(s.host)}:${s.port}</code></div>
              </div>
              <div style="display:flex;gap:6px;flex-wrap:wrap">
                <button type="button" class="btn-secondary" data-ssh-test="${esc(s.id)}">Test</button>
                <button type="button" class="btn-secondary" data-ssh-exec="${esc(s.id)}">Run Cmd</button>
                <button type="button" class="btn-primary" data-ssh-deploy="${esc(s.id)}">Deploy 24/7</button>
                <button type="button" class="icon-btn" data-ssh-del="${esc(s.id)}" title="Delete">${icon('trash', 15)}</button>
              </div>
            </div>
            ${vitalsLine}
          </div>`;
        })
        .join('')
    : '<p style="font-size:13px;color:var(--text-muted)">No SSH servers added yet. Add any Oracle, Hetzner, DigitalOcean, or Raspberry Pi box below.</p>';

  return `<h2>SSH Servers</h2>
    <p class="settings-lead">Connect any VPS or Linux machine over SSH, inspect live vitals, or deploy Monobot 24/7 with automatic HTTPS.</p>
    ${list}
    <div id="sshOutputBox" class="card-box" hidden style="font-family:var(--mono);font-size:11.5px;white-space:pre-wrap;max-height:220px;overflow:auto"></div>
    <form id="addSshForm" class="card-box" style="margin-top:12px">
      <div style="font-weight:600;margin-bottom:8px">Add SSH Server</div>
      <div class="row-grid">
        <div class="field"><label>Alias</label><input name="alias" placeholder="Oracle VPS" required></div>
        <div class="field"><label>Host / IP</label><input name="host" placeholder="84.235.x.x" required></div>
      </div>
      <div class="row-grid">
        <div class="field"><label>Username</label><input name="username" placeholder="ubuntu" required></div>
        <div class="field"><label>Port</label><input name="port" type="number" value="22" min="1" max="65535"></div>
      </div>
      <div class="field"><label>SSH Key Path (optional)</label><input name="key_path" placeholder="~/.ssh/id_ed25519"></div>
      <button type="submit" class="btn-primary">Add Server</button>
    </form>`;
}

function renderArtifactsPane(state) {
  const list = state.artifacts.length
    ? state.artifacts
        .map(
          (a) => `<div class="card-box" style="display:flex;justify-content:space-between;align-items:center;gap:10px">
            <div>
              <div style="font-weight:600">${esc(a.title)}</div>
              <div style="font-size:12px;color:var(--text-muted)"><code>${esc(a.filename)}</code> · ${formatBytes(a.size)}</div>
            </div>
            <button type="button" class="btn-secondary" data-open-artifact="${esc(a.id)}">Open</button>
          </div>`
        )
        .join('')
    : '<p style="font-size:13px;color:var(--text-muted)">No markdown artifacts yet. Ask any bot to "draft a markdown plan".</p>';
  return `<h2>Library</h2><p class="settings-lead">Markdown briefs, email drafts (.eml), and files generated across your workspace.</p>${list}`;
}

function renderMarketplacePane(marketData, preview) {
  const curated = marketData?.curated || [];
  const previewBlock = preview
    ? `<div class="card-box" style="border-color:var(--accent-blue);margin-bottom:14px">
        <div style="display:flex;align-items:center;gap:12px;margin-bottom:10px">
          ${avatarHtml({ id: preview.slug || 'prev', color: preview.color, shape: preview.shape }, 54, false)}
          <div>
            <div style="font-weight:700;font-size:15px">${esc(preview.name)}</div>
            <div style="font-size:12px;color:var(--text-muted)">${esc(preview.role)} · ${esc(preview.source || 'template')}</div>
          </div>
        </div>
        <p style="font-size:12.5px;color:var(--text-secondary);margin:0 0 10px">${esc(preview.description)}</p>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button type="button" class="btn-primary" id="btnConfirmMarketImport">Import Bot into Monobot</button>
          <button type="button" class="btn-secondary" id="btnCancelMarketPreview">Cancel</button>
        </div>
      </div>`
    : '';

  const cards = curated
    .map(
      (t) => `<div class="market-card" style="padding:16px;gap:12px">
        <div class="market-card-head" style="gap:12px">
          ${avatarHtml({ id: t.slug, color: t.color, shape: t.shape }, 42, false)}
          <div style="min-width:0;flex:1">
            <div style="font-weight:700;font-size:14.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(t.name)}</div>
            <div style="font-size:12px;color:var(--text-muted);margin-top:1px">${esc(t.role)}</div>
          </div>
        </div>
        <div class="market-card-desc" style="font-size:12.5px;line-height:1.45;color:var(--text-secondary)">${esc(t.description)}</div>
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:auto">
          <span style="font-size:11px;color:var(--text-muted)">Ready for Muse</span>
          <button type="button" class="btn-primary" style="padding:6px 14px;font-size:12.5px" data-import-slug="${esc(t.slug)}">Add Bot</button>
        </div>
      </div>`
    )
    .join('');

  return `<h2>Bot Marketplace</h2>
    <p class="settings-lead">Paste any public <code>grok.com/marketplace/bots/...</code> link to clone its persona, shape, and color into Monobot, or add a ready-made specialist below.</p>
    <form id="marketPreviewForm" class="card-box" style="padding:16px 18px">
      <div class="field" style="margin-bottom:10px"><label>Grok Bot URL or public description</label>
        <textarea name="input" rows="2" placeholder="https://grok.com/marketplace/bots/... OR paste 'Bot Name: What it does...'"></textarea>
      </div>
      <button type="submit" class="btn-primary">Preview Template</button>
    </form>
    ${previewBlock}
    <div class="conn-sec-head" style="margin-top:18px"><span>Curated Specialists (${curated.length})</span><span style="font-weight:500;color:var(--text-muted)">1-click workspace import</span></div>
    <div class="market-grid" style="gap:12px">${cards || '<p style="font-size:13px;color:var(--text-muted)">Loading templates...</p>'}</div>`;
}

function renderLimitsPane(state) {
  const m = state.muse || {};
  const usage = m.usage || {};
  const hasPct = typeof usage.weekly_percent === 'number';
  const pct = hasPct ? Math.max(0, Math.min(100, usage.weekly_percent)) : 0;
  const mode = state.settings.autonomy_mode || 'ask';
  const maxTurns = state.settings.max_team_turns || 8;
  const activeBots = (state.bots || []).filter((b) => !b.is_archived).length;
  const activeConns = (state.connectors || []).filter((c) => c.status === 'connected').length;
  const weeklyLimitLabel = usage.weekly_limit || (hasPct ? `${pct.toFixed(0)}% used` : 'Waiting for Muse sync');
  const weeklyRemaining = usage.weekly_remaining || (hasPct ? `${(100 - pct).toFixed(0)}% remaining` : 'Synced automatically on next Muse reply');
  const extraTokens = usage.extra_tokens || usage.token_reserve || 'None reported';

  return `<h2>Usage &amp; Limits</h2>
    <p class="settings-lead">Your weekly Muse token limit, extra token balance, and team autonomy guardrails.</p>

    <div class="card-box" style="padding:18px 20px;margin-bottom:14px">
      <div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:8px;gap:12px">
        <div>
          <div style="font-size:12px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;color:var(--text-muted)">Weekly Limit</div>
          <div style="font-size:20px;font-weight:700;margin-top:2px">${esc(String(weeklyLimitLabel))}</div>
        </div>
        <span style="font-size:13px;font-weight:600;color:${pct > 80 ? 'var(--accent-red)' : 'var(--accent-green)'}">${esc(String(weeklyRemaining))}</span>
      </div>
      <div class="quota-bar" style="height:8px;margin-bottom:12px"><div class="quota-fill" style="width:${hasPct ? pct : 0}%;background:${pct > 80 ? 'var(--accent-red)' : 'var(--accent-blue)'}"></div></div>
      <div style="display:flex;justify-content:space-between;align-items:center;padding-top:10px;border-top:1px solid var(--border);font-size:13px">
        <span style="color:var(--text-secondary)">Extra / Bonus Tokens</span>
        <strong style="color:var(--text-primary)">${esc(String(extraTokens))}</strong>
      </div>
    </div>

    <div class="row-grid" style="margin-bottom:14px">
      <div class="card-box" style="margin:0;padding:14px 16px">
        <div style="font-size:12px;color:var(--text-muted)">Active Bots</div>
        <div style="font-size:20px;font-weight:700;margin-top:2px">${activeBots}</div>
      </div>
      <div class="card-box" style="margin:0;padding:14px 16px">
        <div style="font-size:12px;color:var(--text-muted)">Connected Apps</div>
        <div style="font-size:20px;font-weight:700;margin-top:2px">${activeConns}</div>
      </div>
    </div>

    <div class="card-box">
      <div style="font-weight:700;margin-bottom:8px">Autonomy Mode</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <button type="button" class="${mode === 'ask' ? 'btn-primary' : 'btn-secondary'}" data-set-autonomy="ask">Ask first</button>
        <button type="button" class="${mode === 'auto' ? 'btn-primary' : 'btn-secondary'}" data-set-autonomy="auto">Auto routines</button>
        <button type="button" class="${mode === 'delegate' ? 'btn-primary' : 'btn-secondary'}" data-set-autonomy="delegate">Delegate reversible</button>
      </div>
      <div style="font-size:12px;color:var(--text-muted);margin-top:8px">External sends, cancellations, and server changes always require your explicit confirmation.</div>
    </div>

    <div class="card-box">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <strong>Max Dream Team turns per message</strong>
        <span style="font-weight:700" id="turnsLabel">${maxTurns}</span>
      </div>
      <input type="range" id="turnsSlider" min="2" max="20" value="${maxTurns}" style="width:100%">
    </div>`;
}

export function renderCommandPalette(state, query = '') {
  const q = query.trim().toLowerCase();
  const items = [
    ...state.bots.filter((b) => !b.is_archived).map((b) => ({ kind: 'bot', id: b.id, label: b.name, sub: b.role, bot: b })),
    ...state.teams.map((t) => ({ kind: 'team', id: t.id, label: t.name, sub: `${t.member_ids.length} bots · Dream Team`, team: t })),
    { kind: 'action', id: 'settings:muse', label: 'Open Muse Setup', sub: 'Settings · Auto-Sync & Key' },
    { kind: 'action', id: 'settings:connectors', label: 'Open Connectors & MCP', sub: 'Settings · Policies, Vault & Webhooks' },
    { kind: 'action', id: 'settings:general', label: 'Open Quiet Hours & Memory', sub: 'Settings · General' },
    { kind: 'action', id: 'pair', label: 'Pair Phone (QR)', sub: 'Install Mobile PWA' },
  ].filter((it) => !q || (it.label || '').toLowerCase().includes(q) || (it.sub || '').toLowerCase().includes(q));

  const rows = items.slice(0, 10).map((it, idx) => `<button type="button" class="card-box cmd-item" data-cmd-kind="${esc(it.kind)}" data-cmd-id="${esc(it.id)}" style="width:100%;text-align:left;cursor:pointer;display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;padding:10px 12px${idx === 0 ? ';border-color:var(--border-strong)' : ''}">
    <span style="display:flex;align-items:center;gap:10px">
      ${it.bot ? avatarHtml(it.bot, 26, false) : it.team ? avatarHtml({ id: it.id, color: it.team.color, shape: 'flower' }, 26, false) : icon('sparkles', 16)}
      <span><div style="font-weight:600;font-size:13.5px">${esc(it.label)}</div><div style="font-size:11.5px;color:var(--text-muted)">${esc(it.sub)}</div></span>
    </span>
    <span style="font-size:11px;color:var(--text-muted)">Enter ↵</span>
  </button>`).join('');

  return `<div class="modal-head">
      <span style="font-weight:700;font-size:14px">Quick Switcher</span>
      <button type="button" class="icon-btn" data-close-modal>${icon('close', 16)}</button>
    </div>
    <div class="field" style="margin-bottom:10px"><input id="cmdPaletteInput" type="search" value="${esc(query)}" placeholder="Jump to bot, team, or setting..." autofocus></div>
    <div id="cmdPaletteList">${rows || '<p style="font-size:12.5px;color:var(--text-muted)">No matching bots or actions.</p>'}</div>`;
}

export function renderOnboardingModal(state, step = 1, museInfo = null) {
  const dots = [1, 2, 3, 4].map((n) => `<span class="onboard-dot ${n <= step ? 'active' : ''}"></span>`).join('');
  const connected = Boolean(state.muse.connected);
  const hubActive = Boolean(state.oauth_hub?.configured);
  let body = '';
  if (step === 1) {
    const theme = state.settings.theme || 'light';
    body = `<h2 style="text-align:center;margin:0 0 6px">Welcome to Monobot</h2>
      <p style="text-align:center;font-size:13.5px;color:var(--text-muted);margin:0 0 18px">Pick your look. You can change this anytime in Settings.</p>
      <div class="theme-grid">
        <button type="button" class="theme-card ${theme === 'light' ? 'active' : ''}" data-set-theme="light" data-stay-onboard="1">
          <div class="theme-preview tp-light"><div class="tp-side"></div><div class="tp-main"></div></div>Light
        </button>
        <button type="button" class="theme-card ${theme === 'dark' ? 'active' : ''}" data-set-theme="dark" data-stay-onboard="1">
          <div class="theme-preview tp-dark"><div class="tp-side"></div><div class="tp-main"></div></div>Dark
        </button>
        <button type="button" class="theme-card ${theme === 'system' ? 'active' : ''}" data-set-theme="system" data-stay-onboard="1">
          <div class="theme-preview tp-sys"><div class="tp-side"></div><div class="tp-main"></div></div>System
        </button>
      </div>
      <div style="display:flex;justify-content:space-between;margin-top:14px">
        <button type="button" class="btn-secondary" data-finish-onboard>Skip</button>
        <button type="button" class="btn-primary" data-onboard-step="2">Next: Connect Muse</button>
      </div>`;
  } else if (step === 2) {
    const baseUrl = museInfo?.base_url || state.network?.public_url || window.location.origin;
    let host = '';
    try { host = new URL(baseUrl).host; } catch { host = baseUrl.replace(/^https?:\/\//, ''); }
    const apiKey = museInfo?.api_key || '';
    const maskedKey = apiKey ? '••••••••••••••••••••••••' : 'Generating...';
    const promptPreview = museInfo?.prompt || 'Loading your 1-command Muse setup prompt...';
    body = `<h2 style="text-align:center;margin:0 0 6px">Connect Muse in 30 seconds</h2>
      <p style="text-align:center;font-size:13px;color:var(--text-muted);margin:0 0 12px">Copy this <strong>1-command prompt</strong> and paste it into <a href="https://muse.ai/" target="_blank" rel="noopener">muse.ai</a>. If Muse asks for your secure connector credentials, copy Host &amp; Key below.</p>
      <div class="card-box" style="margin-bottom:10px">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:8px;flex-wrap:wrap">
          <div style="display:flex;align-items:center;gap:6px"><span class="status-dot ${connected ? 'online' : ''}" style="margin:0"></span><strong>${connected ? 'Connected to Muse' : 'Waiting for Muse...'}</strong></div>
          <div style="display:flex;gap:8px">
            <button type="button" class="btn-primary" id="btnCopyMusePrompt">Copy 1-Command Prompt</button>
            <a class="btn-secondary" style="text-decoration:none;display:inline-flex;align-items:center;gap:5px" href="https://muse.ai/" target="_blank" rel="noopener">Open Muse ${icon('external', 13)}</a>
          </div>
        </div>
        <textarea id="musePromptBox" rows="3" readonly style="width:100%;font-family:var(--mono);font-size:11.5px;padding:8px 10px;border-radius:10px;border:1px solid var(--border);background:var(--bg-input);color:var(--text-secondary);resize:none">${esc(promptPreview)}</textarea>
      </div>
      <div class="row-grid" style="margin-bottom:4px">
        <div class="card-box" style="padding:10px 12px;margin:0">
          <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:4px">Allowed Hostname</div>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
            <code style="font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(host)}</code>
            <button type="button" class="btn-secondary" style="padding:4px 10px;font-size:11.5px;flex-shrink:0" id="btnCopyMuseHost" data-host="${esc(host)}">Copy</button>
          </div>
        </div>
        <div class="card-box" style="padding:10px 12px;margin:0">
          <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:4px">Muse X-API-Key</div>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
            <code style="font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(maskedKey)}</code>
            <button type="button" class="btn-secondary" style="padding:4px 10px;font-size:11.5px;flex-shrink:0" id="btnCopyMuseKey">Copy</button>
          </div>
        </div>
      </div>
      <div style="display:flex;justify-content:space-between;margin-top:14px">
        <button type="button" class="btn-secondary" data-onboard-step="1">Back</button>
        <button type="button" class="btn-primary" data-onboard-step="3">Next: Unlock 1,500+ Apps</button>
      </div>`;
  } else if (step === 3) {
    const strip = ['gmail', 'gcal', 'github', 'slack', 'notion', 'stripe']
      .map((id) => `<span class="brand-logo-box sm">${brandLogo(id, 18)}</span>`)
      .join('');
    body = `<h2 style="text-align:center;margin:0 0 6px">Unlock 1,500+ Apps in 30s</h2>
      <p style="text-align:center;font-size:13px;color:var(--text-muted);margin:0 0 10px">Paste 1 free Composio key once to connect Gmail, Calendar, GitHub, Slack, Notion, Stripe, Linear &amp; 1,500+ apps in 1 click inside Monobot — never touch Composio again.</p>
      <div class="onboard-logo-strip">${strip}</div>
      <video src="/assets/composio-guide.mp4" autoplay loop muted playsinline style="width:100%;border-radius:12px;border:1px solid var(--border);margin:0 0 12px;background:#fff;display:block"></video>
      ${
        hubActive
          ? `<div class="card-box" style="text-align:center;border-color:rgba(22,163,74,0.35)">
               <strong style="color:var(--accent-green)">1-Click OAuth Hub Active</strong>
               <div style="font-size:12px;color:var(--text-muted);margin-top:4px">All 1,500+ apps are unlocked inside Settings → Connectors.</div>
             </div>`
          : `<form id="onboardOAuthForm" class="card-box">
               <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:8px;flex-wrap:wrap">
                 <strong style="font-size:13px">Free 100k calls/month</strong>
                 <a class="btn-secondary" style="text-decoration:none;padding:4px 10px;font-size:11.5px" href="https://platform.composio.dev/" target="_blank" rel="noopener">Get Project API Key (30s) ${icon('external', 11)}</a>
               </div>
               <div style="display:flex;gap:8px;flex-wrap:wrap">
                 <input name="api_key" type="password" placeholder="ak_... (paste Composio API key)" required style="flex:1;min-width:190px;padding:8px 10px;border-radius:10px;border:1px solid var(--border-strong);background:var(--bg-input);color:var(--text-primary);font-size:13px">
                 <button type="submit" class="btn-primary">Unlock 1,500+ Apps</button>
               </div>
             </form>`
      }
      <div style="display:flex;justify-content:space-between;margin-top:14px">
        <button type="button" class="btn-secondary" data-onboard-step="2">Back</button>
        <button type="button" class="btn-primary" data-onboard-step="4">${hubActive ? 'Next: Launch' : 'Skip for now'}</button>
      </div>`;
  } else {
    body = `<h2 style="text-align:center;margin:0 0 6px">Ready to launch</h2>
      <p style="text-align:center;font-size:13px;color:var(--text-muted);margin:0 0 16px">Import a template from the Grok Bot Marketplace or jump straight into your workspace.</p>
      <div class="row-grid" style="margin-bottom:16px">
        <button type="button" class="card-box" style="cursor:pointer;text-align:left" data-open-market-onboard>
          <div style="margin-bottom:6px;color:var(--text-primary)">${icon('store', 20)}</div>
          <strong>Grok Marketplace</strong>
          <div style="font-size:12px;color:var(--text-muted)">Import curated or Grok URL bot templates</div>
        </button>
        <button type="button" class="card-box" style="cursor:pointer;text-align:left" data-finish-onboard>
          <div style="margin-bottom:6px;color:var(--text-primary)">${icon('sparkles', 20)}</div>
          <strong>Start chatting</strong>
          <div style="font-size:12px;color:var(--text-muted)">Open Mono - Chief of Staff now</div>
        </button>
      </div>
      <div style="display:flex;justify-content:space-between">
        <button type="button" class="btn-secondary" data-onboard-step="3">Back</button>
        <button type="button" class="btn-primary" data-finish-onboard>Enter Monobot</button>
      </div>`;
  }

  return `<div class="avatar-hero-preview" style="padding-top:4px">${avatarHtml({ id: 'bot_chief', color: '#111111', shape: 'circle' }, 54, true)}</div>
    <div class="onboard-steps">${dots}</div>
    ${body}`;
}

export function renderEmailDraftModal(botId) {
  return `<div class="modal-head">
      <h2>Draft Email (.eml)</h2>
      <button type="button" class="icon-btn" data-close-modal>${icon('close', 16)}</button>
    </div>
    <p style="font-size:12.5px;color:var(--text-muted);margin-top:0">Creates a downloadable <code>.eml</code> file inside this chat. Nothing is ever sent automatically.</p>
    <form id="emailDraftForm">
      <input type="hidden" name="bot_id" value="${esc(botId)}">
      <div class="field"><label>To</label><input name="to" placeholder="recipient@example.com"></div>
      <div class="field"><label>Subject</label><input name="subject" placeholder="Quick follow-up" required></div>
      <div class="field"><label>Body</label><textarea name="body" rows="6" placeholder="Write your email draft..." required></textarea></div>
      <button type="submit" class="btn-primary" style="width:100%">Save .eml Draft in Chat</button>
    </form>`;
}

export function renderPairModal(pairData) {
  const url = pairData.public_url || pairData.lan_url;
  return `<div class="modal-head">
      <h2>Pair Phone (PWA)</h2>
      <button type="button" class="icon-btn" data-close-modal>${icon('close', 16)}</button>
    </div>
    <p style="font-size:13px;color:var(--text-secondary);margin-top:0">
      Scan the QR code with your phone camera or open the link below. Then tap <strong>Share → Add to Home Screen</strong>.
    </p>
    <div style="display:flex;justify-content:center;margin:10px 0">${pairData.qr_svg || ''}</div>
    <div class="pair-code-box">${esc(pairData.code)}</div>
    <div class="card-box">
      <div style="font-size:12px;color:var(--text-muted);margin-bottom:4px">Pairing URL</div>
      <code style="word-break:break-all">${esc(pairData.pair_url)}</code>
      <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap">
        <button type="button" class="btn-primary" data-copy-text="${esc(pairData.pair_url)}">Copy Pairing Link</button>
        <button type="button" class="btn-secondary" data-copy-text="${esc(url)}">Copy Base URL</button>
      </div>
    </div>`;
}
