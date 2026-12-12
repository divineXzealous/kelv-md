'use strict';
/**
 * Kelvin MD gateway: owns the WhatsApp (Baileys) connection and bridges it to the Python bot.
 *   WhatsApp <-> this file <-> HTTP (127.0.0.1) <-> app.py / core.py / plugin_*.py
 * Start with:  npm start     (it also launches and supervises the Python side)
 */
const fs = require('fs');
const path = require('path');
const http = require('http');
const crypto = require('crypto');
const { spawn } = require('child_process');

const ROOT = path.resolve(__dirname, '..');
loadDotEnv(path.join(ROOT, '.env'));

const PY_PORT = Number(process.env.PORT || 5000);
const GW_PORT = Number(process.env.GW_PORT || 3001);
const SECRET = process.env.GW_SECRET || crypto.randomBytes(24).toString('hex');
const SESSION_DIR = path.resolve(ROOT, process.env.SESSION_DIR || 'session');
const PAIR_NUMBER = (process.env.PAIR_NUMBER || process.env.OWNER_NUMBER || '').replace(/\D/g, '');
const PY_URL = `http://127.0.0.1:${PY_PORT}`;

function loadDotEnv(file) {
  if (!fs.existsSync(file)) return;
  for (const line of fs.readFileSync(file, 'utf8').split(/\r?\n/)) {
    const m = line.match(/^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$/);
    if (!m || process.env[m[1]] !== undefined) continue;
    process.env[m[1]] = m[2].replace(/^(['"])(.*)\1$/, '$2');
  }
}
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
const sleep = ms => new Promise(r => setTimeout(r, ms));

// ------------------------------------------------------------------ python supervisor
let pyProc = null;
function startPython() {
  if (process.env.NO_PYTHON === '1') return;
  const exe = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
  pyProc = spawn(exe, ['app.py'], {
    cwd: ROOT, stdio: 'inherit',
    env: { ...process.env, TRANSPORT: 'baileys', GW_SECRET: SECRET, GW_PORT: String(GW_PORT), PORT: String(PY_PORT) },
  });
  pyProc.on('exit', code => { log(`python exited (${code}), restarting in 2s`); pyProc = null; setTimeout(startPython, 2000); });
  pyProc.on('error', e => log('could not start python:', e.message));
}

// ------------------------------------------------------------------ state
let sock = null;
let me = { jids: new Set(), uid: '' };
let cfg = {};
const msgCache = new Map();           // id -> raw WAMessage (for download / react / quote / resend)
const sentIds = new Set();            // ids sent by us, never processed as input
const textCache = new Map();          // id -> text (antiedit)
const lidToPn = new Map();            // lid jid -> phone digits
const uidToJid = new Map();           // phone digits -> last seen jid (so "to: 2348..." works for lid users)
const contacts = new Set();           // phone jids seen, used for status audience

const digits = s => String(s || '').split('@')[0].split(':')[0].replace(/\D/g, '');
const isPN = j => /@s\.whatsapp\.net$/.test(j || '');
const isLid = j => /@lid$/.test(j || '');
const normJid = j => String(j || '').replace(/:\d+@/, '@');

function remember(map, key, val, max) {
  map.set(key, val);
  if (map.size > max) map.delete(map.keys().next().value);
}
function learn(...jids) {                 // learn lid<->pn pairs from alternate fields
  const pn = jids.find(isPN), lid = jids.find(isLid);
  if (pn && lid) lidToPn.set(normJid(lid), digits(pn));
  if (pn) { uidToJid.set(digits(pn), normJid(pn)); contacts.add(normJid(pn)); }
  if (lid && !pn && lidToPn.has(normJid(lid))) uidToJid.set(lidToPn.get(normJid(lid)), normJid(lid));
}
function uidOf(...jids) {
  const pn = jids.find(isPN);
  if (pn) return digits(pn);
  const lid = jids.find(isLid);
  if (lid) return lidToPn.get(normJid(lid)) || digits(lid);
  return digits(jids[0]);
}
function toJid(to) {
  if (String(to).includes('@')) return to;
  return uidToJid.get(String(to)) || `${digits(to)}@s.whatsapp.net`;
}

function safeJson(v) {
  return JSON.stringify(v, (k, x) => {
    if (typeof x === 'bigint') return x.toString();
    if (x && typeof x === 'object' && typeof x.toNumber === 'function' && 'low' in x) return x.toNumber();
    if (x && x.type === 'Buffer' && Array.isArray(x.data)) return undefined;
    return x;
  });
}
function revive(v) {                      // {"$b64": "..."} -> Buffer, recursively
  if (Array.isArray(v)) return v.map(revive);
  if (v && typeof v === 'object') {
    if (typeof v.$b64 === 'string') return Buffer.from(v.$b64, 'base64');
    return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, revive(x)]));
  }
  return v;
}

// ------------------------------------------------------------------ message parsing
const WRAPPERS = ['ephemeralMessage', 'viewOnceMessage', 'viewOnceMessageV2', 'viewOnceMessageV2Extension',
  'documentWithCaptionMessage', 'editedMessage'];
const MEDIA = { imageMessage: 'image', videoMessage: 'video', audioMessage: 'audio', documentMessage: 'document', stickerMessage: 'sticker' };

function unwrap(message) {
  let c = message, viewOnce = false;
  for (let i = 0; i < 6 && c; i++) {
    const k = WRAPPERS.find(w => c[w]);
    if (!k) break;
    if (k.startsWith('viewOnce')) viewOnce = true;
    c = c[k].message || c;
  }
  const t = c && Object.keys(c).find(x => MEDIA[x]);
  if (t && c[t] && c[t].viewOnce) viewOnce = true;
  return { c, viewOnce };
}
function describe(msg) {
  const { c, viewOnce } = unwrap(msg.message || {});
  if (!c) return null;
  const mt = Object.keys(c).find(x => MEDIA[x]);
  const body = mt ? c[mt] : null;
  const ext = c.extendedTextMessage;
  const ctxInfo = (body && body.contextInfo) || (ext && ext.contextInfo) ||
    Object.values(c).find(v => v && typeof v === 'object' && v.contextInfo)?.contextInfo || {};
  const text = c.conversation || (ext && ext.text) || (body && body.caption) ||
    c.buttonsResponseMessage?.selectedButtonId || c.listResponseMessage?.singleSelectReply?.selectedRowId ||
    c.templateButtonReplyMessage?.selectedId || '';
  let media = null;
  if (mt) {
    media = { kind: MEDIA[mt], mime: body.mimetype || '', filename: body.fileName || '', caption: body.caption || '',
      sha: body.fileSha256 ? Buffer.from(body.fileSha256).toString('hex') : '', viewOnce };
  }
  return { c, text, media, ctxInfo, viewOnce, protocol: c.protocolMessage };
}

// ------------------------------------------------------------------ talking to python
async function toPython(ev, tries = 15) {
  for (let i = 0; i < tries; i++) {
    try {
      const r = await fetch(`${PY_URL}/gw/event`, {
        method: 'POST', headers: { 'content-type': 'application/json', 'x-secret': SECRET }, body: JSON.stringify(ev),
      });
      if (r.ok) return;
    } catch (_) { /* python not up yet */ }
    await sleep(1000);
  }
  log('could not deliver event to python:', ev.type);
}
async function refreshConfig() {
  try {
    const r = await fetch(`${PY_URL}/gw/config`, { headers: { 'x-secret': SECRET } });
    if (r.ok) cfg = await r.json();
  } catch (_) { /* ignore */ }
}

// ------------------------------------------------------------------ incoming
async function onUpsert({ messages, type }) {
  if (type !== 'notify' && type !== 'append') return;
  for (const msg of messages || []) {
    try { await onMessage(msg, type); } catch (e) { log('message error:', e && e.stack || e); }
  }
}

async function onMessage(msg, type) {
  const key = msg.key || {};
  if (!key.id || !msg.message) return;
  const chat = key.remoteJid;
  if (!chat || chat.endsWith('@broadcast') && chat !== 'status@broadcast') return;
  if (chat.endsWith('@newsletter')) return;
  if (sentIds.has(key.id)) return;
  remember(msgCache, key.id, msg, 3000);
  const d = describe(msg);
  if (!d) return;
  const isGroup = chat.endsWith('@g.us');
  learn(key.participant, key.participantAlt, key.remoteJid, key.remoteJidAlt);

  // ---- status updates
  if (chat === 'status@broadcast') {
    if (key.fromMe || type !== 'notify') return;
    if (cfg.autostatus) { try { await sock.readMessages([key]); } catch (_) {} }
    if (cfg.autoreactstatus && key.participant) {
      try {
        await sock.sendMessage('status@broadcast', { react: { key, text: '💚' } },
          { statusJidList: [normJid(key.participant), [...me.jids].find(isPN)].filter(Boolean) });
      } catch (_) {}
    }
    return;
  }
  if (type !== 'notify') return;

  const sender = key.fromMe ? me.uid : uidOf(key.participant, key.participantAlt, key.remoteJidAlt, isGroup ? undefined : chat);
  const senderJid = key.fromMe ? [...me.jids][0] : (key.participant || chat);

  // ---- protocol messages: revoke / edit
  if (d.protocol) {
    const p = d.protocol;
    if (p.type === 0 && p.key) {               // REVOKE
      await toPython({ type: 'delete', chat, id: p.key.id, sender, isGroup });
    } else if (p.type === 14 && p.key && p.editedMessage) {   // MESSAGE_EDIT
      const nd = describe({ message: p.editedMessage });
      await toPython({ type: 'edit', chat, id: p.key.id, sender, isGroup, old: textCache.get(p.key.id) || '', text: nd ? nd.text : '' });
    }
    return;
  }

  // our own messages: only commands (prefix) or the self-chat are treated as input
  if (key.fromMe) {
    const selfChat = [...me.jids].some(j => normJid(j) === normJid(chat));
    if (!selfChat && !(d.text || '').startsWith(cfg.prefix || '/')) return;
  }
  if (d.text) remember(textCache, key.id, d.text, 3000);

  if (cfg.autorecording) { sock.sendPresenceUpdate('recording', chat).catch(() => {}); }

  const mentions = (d.ctxInfo.mentionedJid || []).map(normJid);
  const quotedParticipant = d.ctxInfo.participant ? normJid(d.ctxInfo.participant) : null;
  const botMentioned = mentions.some(j => [...me.jids].map(normJid).includes(j)) ||
    (quotedParticipant && [...me.jids].map(normJid).includes(quotedParticipant)) ||
    !isGroup;
  const quotedFrom = quotedParticipant;
  if (quotedParticipant) learn(quotedParticipant);

  // keep the quoted message resolvable: WhatsApp gives its content inside contextInfo
  if (d.ctxInfo.stanzaId && d.ctxInfo.quotedMessage && !msgCache.has(d.ctxInfo.stanzaId)) {
    const qm = { key: { remoteJid: chat, id: d.ctxInfo.stanzaId, participant: d.ctxInfo.participant, fromMe: false }, message: d.ctxInfo.quotedMessage };
    remember(msgCache, d.ctxInfo.stanzaId, qm, 3000);
    const qd = describe(qm);
    if (qd && qd.text) remember(textCache, d.ctxInfo.stanzaId, qd.text, 3000);
  }

  await toPython({
    type: 'message', id: key.id, chat, isGroup, sender, senderJid: normJid(senderJid), name: msg.pushName || '',
    text: d.text, media: d.media, reply_to: d.ctxInfo.stanzaId || null, quoted_sender: quotedFrom,
    quoted_text: d.ctxInfo.stanzaId ? (textCache.get(d.ctxInfo.stanzaId) || '') : '', mentions, bot_mentioned: !!botMentioned, fromMe: !!key.fromMe, viewOnce: d.viewOnce, ts: Number(msg.messageTimestamp) || 0,
  });
}

// ------------------------------------------------------------------ rpc (python -> whatsapp)
const CALLABLE = new Set(['groupCreate', 'groupLeave', 'groupInviteCode', 'groupRevokeInvite', 'groupParticipantsUpdate',
  'groupUpdateSubject', 'groupUpdateDescription', 'groupSettingUpdate', 'groupToggleEphemeral',
  'groupRequestParticipantsList', 'groupRequestParticipantsUpdate', 'groupAcceptInvite', 'groupGetInviteInfo',
  'groupMemberAddMode', 'groupJoinApprovalMode', 'groupFetchAllParticipating', 'updateBlockStatus', 'fetchBlocklist',
  'updateProfilePicture', 'removeProfilePicture', 'updateProfileName', 'updateProfileStatus', 'profilePictureUrl',
  'fetchStatus', 'onWhatsApp', 'sendPresenceUpdate', 'presenceSubscribe', 'chatModify', 'rejectCall',
  'fetchPrivacySettings', 'updateLastSeenPrivacy', 'updateOnlinePrivacy', 'updateProfilePicturePrivacy',
  'updateStatusPrivacy', 'updateReadReceiptsPrivacy', 'updateGroupsAddPrivacy', 'updateCallPrivacy']);

function buildContent(a) {
  const mentions = (a.mentions || []).map(String);
  const src = a.b64 ? Buffer.from(a.b64, 'base64') : (a.url ? { url: a.url } : null);
  const vo = a.viewOnce ? { viewOnce: true } : {};
  switch (a.kind || 'text') {
    case 'text': return { text: a.text || '', ...(mentions.length ? { mentions } : {}), ...(a.mentionAll ? { mentionAll: true } : {}) };
    case 'image': return { image: src, caption: a.caption || undefined, mentions, ...vo };
    case 'video': return { video: src, caption: a.caption || undefined, mimetype: a.mime || undefined, gifPlayback: !!a.gif, mentions, ...vo };
    case 'audio': return { audio: src, mimetype: a.mime || 'audio/mpeg', ptt: !!a.ptt, ...vo };
    case 'document': return { document: src, mimetype: a.mime || 'application/octet-stream', fileName: a.filename || 'file', caption: a.caption || undefined, mentions };
    case 'sticker': return { sticker: src };
    case 'contact': return { contacts: { displayName: a.name || 'Contacts', contacts: a.contacts } };
    case 'poll': return { poll: { name: a.name, values: a.values, selectableCount: a.selectable || 1 } };
    default: throw new Error('unknown kind ' + a.kind);
  }
}

async function post(to, content, a = {}) {
  const opts = {};
  if (a.quoted && msgCache.has(a.quoted)) opts.quoted = msgCache.get(a.quoted);
  const res = await sock.sendMessage(toJid(to), content, opts);
  if (res && res.key && res.key.id) { sentIds.add(res.key.id); trimSet(sentIds, 2000); }
  return res;
}
function trimSet(s, max) { while (s.size > max) s.delete(s.values().next().value); }

function normalizeGroup(md) {
  const parts = (md.participants || []).map(p => {
    const id = p.id || p.jid;
    learn(id, p.phoneNumber, p.lid, p.jid);
    const uid = p.phoneNumber ? digits(p.phoneNumber) : uidOf(id);
    return { id, uid, lid: p.lid || (isLid(id) ? id : null), admin: p.admin === 'admin' || p.admin === 'superadmin' || p.admin === true, super: p.admin === 'superadmin' };
  });
  const mine = [...me.jids].map(normJid);
  const meP = parts.find(p => mine.includes(normJid(p.id)) || (p.lid && mine.includes(normJid(p.lid))) || p.uid === me.uid);
  return {
    id: md.id, subject: md.subject, desc: md.desc || '', owner: md.owner ? uidOf(md.owner, md.ownerPn) : '',
    size: md.size || parts.length, announce: !!md.announce, restrict: !!md.restrict, joinApproval: !!md.joinApprovalMode,
    ephemeral: md.ephemeralDuration || 0, creation: Number(md.creation) || 0, participants: parts, me_admin: !!(meP && meP.admin),
  };
}

const OPS = {
  async send(a) {
    const res = await post(a.to, buildContent(a), a);
    return { id: res && res.key && res.key.id };
  },
  async read(a) {
    const m = msgCache.get(a.id); if (!m) return false;
    await sock.readMessages([m.key]);
    if (a.typing) await sock.sendPresenceUpdate('composing', m.key.remoteJid);
    return true;
  },
  async react(a) {
    const m = msgCache.get(a.id); if (!m) return false;
    await sock.sendMessage(m.key.remoteJid, { react: { text: a.emoji, key: m.key } });
    return true;
  },
  async delete(a) {
    const m = msgCache.get(a.id); if (!m) throw new Error('message not in cache');
    await sock.sendMessage(m.key.remoteJid, { delete: m.key });
    return true;
  },
  async resend(a) {                       // forward a cached message (antidelete, vv)
    const m = msgCache.get(a.id); if (!m) throw new Error('message not in cache');
    const d = describe(m);
    if (d && d.media) {
      const buf = await dl(m);
      const c = buildContent({ kind: d.media.kind, b64: buf.toString('base64'), mime: d.media.mime, filename: d.media.filename,
        caption: [a.caption, d.media.caption].filter(Boolean).join('\n'), ptt: d.c.audioMessage && d.c.audioMessage.ptt });
      return OPS.sendRaw(a.to, c);
    }
    return OPS.sendRaw(a.to, { text: [a.caption, d && d.text].filter(Boolean).join('\n') });
  },
  async sendRaw(to, content) { const r = await post(to, content); return { id: r && r.key && r.key.id }; },
  async download(a) {
    const m = msgCache.get(a.id); if (!m) throw new Error('that message is no longer cached');
    const d = describe(m);
    const buf = await dl(m);
    return { b64: buf.toString('base64'), mime: d && d.media ? d.media.mime : '' };
  },
  async group_meta(a) { return normalizeGroup(await sock.groupMetadata(a.jid)); },
  async groups_all() {
    const all = await sock.groupFetchAllParticipating();
    return Object.values(all).map(g => ({ id: g.id, subject: g.subject, size: g.size || (g.participants || []).length }));
  },
  async call(a) {
    if (!CALLABLE.has(a.fn)) throw new Error('not allowed: ' + a.fn);
    const args = revive(a.args || []);
    const r = await sock[a.fn](...args);
    return r === undefined ? true : JSON.parse(safeJson(r));
  },
  async getpp(a) {
    const url = await sock.profilePictureUrl(toJid(a.jid), 'image');
    const r = await fetch(url);
    return { b64: Buffer.from(await r.arrayBuffer()).toString('base64') };
  },
  async status(a) {
    const audience = [...new Set([...contacts, ...[...me.jids].filter(isPN).map(normJid), ...(a.extra || [])])];
    const content = a.kind === 'text'
      ? { text: a.text, backgroundColor: a.bg || '#128C7E', font: a.font || 2 }
      : buildContent(a);
    const res = await sock.sendMessage('status@broadcast', content, { statusJidList: audience });
    if (res && res.key) { sentIds.add(res.key.id); trimSet(sentIds, 2000); }
    return { audience: audience.length };
  },
  async me() { return { uid: me.uid, jids: [...me.jids], contacts: contacts.size }; },
};
let B = {};
async function dl(msg) {
  const fn = B.downloadMediaMessage;
  if (!fn) throw new Error('downloadMediaMessage is not exported by this baileys build');
  return fn(msg, 'buffer', {}, { logger: silent, reuploadRequest: sock.updateMediaMessage });
}

function startRpc() {
  const srv = http.createServer((req, res) => {
    if (req.method !== 'POST' || req.url !== '/rpc' || req.headers['x-secret'] !== SECRET) { res.writeHead(403); return res.end(); }
    const chunks = [];
    req.on('data', c => chunks.push(c));
    req.on('end', async () => {
      let out;
      try {
        const a = JSON.parse(Buffer.concat(chunks).toString() || '{}');
        if (!sock || !sock.user) throw new Error('WhatsApp is not connected yet');
        if (!OPS[a.op] || a.op === 'sendRaw') throw new Error('unknown op ' + a.op);
        out = { ok: true, result: await OPS[a.op](a) };
      } catch (e) { out = { ok: false, error: String(e && e.message || e) }; }
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end(safeJson(out));
    });
  });
  srv.listen(GW_PORT, '127.0.0.1', () => log(`gateway rpc on 127.0.0.1:${GW_PORT}`));
}

// ------------------------------------------------------------------ connection
const silent = { level: 'silent', child() { return silent; }, trace() {}, debug() {}, info() {}, warn() {}, error() {}, fatal() {} };
let backoff = 2000, pairing = false, connecting = false;

async function loadBaileys() {
  const mod = await import('@itsliaaa/baileys');
  const dflt = mod.default;
  B = { ...(dflt && typeof dflt === 'object' ? dflt : {}), ...mod };
  B.makeWASocket = typeof dflt === 'function' ? dflt : (B.makeWASocket || B.default);
  if (typeof B.makeWASocket !== 'function') throw new Error('could not find makeWASocket in @itsliaaa/baileys');
  if (!B.useMultiFileAuthState) throw new Error('useMultiFileAuthState missing in @itsliaaa/baileys');
}

async function connect() {
  if (connecting) return;
  connecting = true;
  try {
    const { state, saveCreds } = await B.useMultiFileAuthState(SESSION_DIR);
    sock = B.makeWASocket({
      auth: state, logger: silent, printQRInTerminal: false, markOnlineOnConnect: false, syncFullHistory: false,
      browser: B.Browsers && B.Browsers.ubuntu ? B.Browsers.ubuntu('Chrome') : ['Ubuntu', 'Chrome', '22.04.4'],
      getMessage: async key => (msgCache.get(key.id) || {}).message,
    });
    sock.ev.on('creds.update', saveCreds);
    sock.ev.on('messages.upsert', onUpsert);
    sock.ev.on('group-participants.update', async u => {
      const parts = (u.participants || []).map(p => {
        const id = typeof p === 'string' ? p : (p.id || p.jid);
        if (p && p.phoneNumber) learn(id, p.phoneNumber);
        return { jid: id, uid: p && p.phoneNumber ? digits(p.phoneNumber) : uidOf(id) };
      });
      await toPython({ type: 'participants', chat: u.id, action: u.action, author: u.author || '', authorUid: u.author ? uidOf(u.author) : '', participants: parts });
    });
    sock.ev.on('messages.delete', async d => {
      for (const k of (d.keys || [])) await toPython({ type: 'delete', chat: k.remoteJid, id: k.id, sender: uidOf(k.participant), isGroup: String(k.remoteJid).endsWith('@g.us') });
    });
    sock.ev.on('call', async calls => {
      for (const c of calls || []) {
        if (c.status !== 'offer') continue;
        if (cfg.anticall) {
          try { await sock.rejectCall(c.id, c.from); await sock.sendMessage(c.from, { text: '📵 Calls are not accepted. Please send a message instead.' }); } catch (_) {}
        }
        await toPython({ type: 'call', from: uidOf(c.from), jid: c.from, video: !!c.isVideo, rejected: !!cfg.anticall });
      }
    });
    sock.ev.on('connection.update', async u => {
      const { connection, lastDisconnect } = u;
      if (connection === 'open') {
        backoff = 2000; pairing = false;
        const user = sock.user || {};
        me.jids = new Set([user.id, user.lid].filter(Boolean).map(normJid));
        me.uid = digits(user.id);
        learn(...me.jids);
        log(`connected as ${me.uid}`);
        await refreshConfig();
        await toPython({ type: 'ready', uid: me.uid, jids: [...me.jids] });
      }
      if (connection === 'close') {
        connecting = false;
        const code = lastDisconnect && lastDisconnect.error && lastDisconnect.error.output && lastDisconnect.error.output.statusCode;
        const loggedOut = code === (B.DisconnectReason && B.DisconnectReason.loggedOut || 401);
        if (loggedOut) {
          log('logged out from WhatsApp. Delete the session folder and start again to pair.');
          fs.rmSync(SESSION_DIR, { recursive: true, force: true });
          pairing = false;
        } else log(`connection closed (${code}), reconnecting`);
        await sleep(backoff); backoff = Math.min(backoff * 2, 30000);
        connect();
      }
    });
    if (!state.creds.registered && !pairing) {
      pairing = true;
      if (!PAIR_NUMBER) { log('Set PAIR_NUMBER (or OWNER_NUMBER) in .env, with country code, to link with a pairing code.'); }
      else {
        await sleep(4000);
        try {
          const code = await sock.requestPairingCode(PAIR_NUMBER);
          const pretty = String(code).match(/.{1,4}/g).join('-');
          log('\n================================\n  PAIRING CODE:  ' + pretty + '\n================================\n' +
            'WhatsApp > Settings > Linked devices > Link a device > Link with phone number instead.');
        } catch (e) { log('pairing code failed:', e.message); pairing = false; }
      }
    }
  } catch (e) {
    log('connect failed:', e && e.stack || e);
    connecting = false; await sleep(backoff); backoff = Math.min(backoff * 2, 30000); connect();
    return;
  }
  connecting = false;
}

(async () => {
  startRpc();
  startPython();
  try { await loadBaileys(); } catch (e) { log('Could not load @itsliaaa/baileys. Run "npm install" first.\n', e.message); process.exit(1); }
  setInterval(refreshConfig, 20000);
  setInterval(() => { if (cfg.alwaysonline && sock && sock.user) sock.sendPresenceUpdate('available').catch(() => {}); }, 25000);
  connect();
})();
process.on('unhandledRejection', e => log('unhandled:', e && e.message || e));
process.on('uncaughtException', e => log('uncaught:', e && e.stack || e));
for (const sg of ['SIGINT', 'SIGTERM']) process.on(sg, () => { if (pyProc) pyProc.kill(); process.exit(0); });
