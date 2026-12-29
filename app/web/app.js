"use strict";
// AkalimAudit — interface. Aucun calcul financier ici : tous les montants viennent du moteur serveur.
const S = {
  token: localStorage.getItem("tok"), user: JSON.parse(localStorage.getItem("usr") || "null"),
  home: [], rappels: [], sync: null, q: "", sort: "crit", filter: "all",
  eid: null, did: null, data: null, dossiers: [], ech: {}, collapsed: localStorage.getItem("side") === "1",
  f: { crit: "", st: "", q: "", cat: "" }, side: "fournisseurs", l6: { st: "", q: "" }, eq: { tranche: "", q: "" }, withEst: true, scenes: [],
};
document.documentElement.dataset.theme = localStorage.getItem("theme") || "light";
function toggleTheme() {
  const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  const apply = () => { document.documentElement.dataset.theme = t; localStorage.setItem("theme", t); };
  if (document.startViewTransition && !matchMedia("(prefers-reduced-motion: reduce)").matches) document.startViewTransition(() => { apply(); killScenes(); return route(true); });
  else { apply(); route(true); }
}
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nf = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const money = (v) => (v === null || v === undefined || v === "" ? "—" : nf.format(Number(v)).replace(/[\u202f\u00a0]/g, " "));
const dh = (v) => (v === null || v === undefined || v === "" ? "—" : money(v) + " DH");
const kdh = (v) => {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v), a = Math.abs(n);
  if (a >= 1e6) return (n / 1e6).toLocaleString("fr-FR", { maximumFractionDigits: 2 }) + " M DH";
  if (a >= 1e4) return Math.round(n / 1e3).toLocaleString("fr-FR").replace(/[\u202f\u00a0]/g, " ") + " k DH";
  return money(n) + " DH";
};
const msg = (t) => esc(t).replace(/\b(\d{4})-(\d{2})-(\d{2})\b/g, "$3/$2/$1").replace(/(-?\d+)\.(\d{2})(?!\d)/g, (_, a, b) => money(a + "." + b));
const dfr = (iso) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "—");
const canC = () => S.user?.role === "COMPTABLE";
const canV = () => S.user?.role === "VERIFICATEUR";
const MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
const mlab = (k) => MOIS[Number(k.slice(5, 7)) - 1] || k;
const ago = (iso) => {
  if (!iso) return "jamais";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 90) return "à l'instant"; if (s < 3600) return `il y a ${Math.round(s / 60)} min`; if (s < 86400) return `il y a ${Math.round(s / 3600)} h`;
  return "le " + dfr(iso);
};

const ICONS = {
  help: "M9.1 9a3 3 0 1 1 3.9 2.8c-.6.3-1 .9-1 1.6V14M12 17.5v.5M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z",
  menu: "M4 6h16M4 12h16M4 18h16", home: "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z",
  dash: "M4 13h6V4H4zM14 20h6v-9h-6zM14 4v4h6V4zM4 20h6v-4H4z", tva: "M19 5 5 19M7.5 9a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3zM16.5 18a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3z",
  clock: "M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z", in: "M12 3v12m0 0 4-4m-4 4-4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2",
  out: "M12 21V9m0 0 4 4m-4-4-4 4M4 7V5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v2", alert: "M12 9v4m0 4h.01M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z",
  bank: "M3 10h18M5 10v8m4-8v8m6-8v8m4-8v8M3 21h18M12 3l9 5H3z", chart: "M3 3v18h18M7 15l4-4 3 3 5-6", check: "M9 11l3 3 8-8M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11",
  rule: "M4 6h10M4 12h16M4 18h7M18 4l2 2-2 2M16 16l2 2-2 2", log: "M9 4h6M8 2h8v4H8zM6 4H5a1 1 0 0 0-1 1v15a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1V5a1 1 0 0 0-1-1h-1M8 11h8M8 15h5",
  bell: "M18 8a6 6 0 1 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0", search: "M21 21l-4.3-4.3M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14z",
  gear: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z",
  key: "M15 7a4 4 0 1 1-3.9 5H9v2H7v2H4v-3l6.1-6.1A4 4 0 0 1 15 7zM16 8h.01",
  users: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM22 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8",
  shield: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z",
  sun: "M12 3v2M12 19v2M5.6 5.6 7 7M17 17l1.4 1.4M3 12h2M19 12h2M5.6 18.4 7 17M17 7l1.4-1.4M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
  moon: "M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z",
  sync: "M21 12a9 9 0 0 1-15.5 6.2M3 12a9 9 0 0 1 15.5-6.2M21 4v5h-5M3 20v-5h5", upload: "M12 16V4m0 0-4 4m4-4 4 4M4 20h16",
  logout: "M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9", mail: "M4 4h16v16H4zM4 6l8 7 8-7", copy: "M9 9h11v11H9zM5 15H4V4h11v1",
  doc: "M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8zM14 3v5h5", x: "M6 6l12 12M18 6 6 18",
};
const ic = (n) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[n] || ""}"/></svg>`;

function toast(m, err = false) { const t = $("#toast"); t.textContent = m; t.className = "on" + (err ? " err" : ""); clearTimeout(t._h); t._h = setTimeout(() => (t.className = ""), err ? 6500 : 3000); }
function tip(html, ev) { const t = $("#tip"); if (!html) { t.className = ""; return; } t.innerHTML = html; t.className = "on"; t.style.left = (ev.cx ?? ev.clientX) + 14 + "px"; t.style.top = (ev.cy ?? ev.clientY) + 14 + "px"; }

async function api(path, opt = {}) {
  const o = { ...opt, headers: { ...(opt.headers || {}) } };
  if (S.token) o.headers.Authorization = "Bearer " + S.token;
  if (o.json !== undefined) { o.body = JSON.stringify(o.json); o.headers["Content-Type"] = "application/json"; delete o.json; }
  const r = await fetch(path, o);
  if (r.status === 401 && path !== "/api/login") { logout(false); throw new Error("Session expirée, reconnectez-vous"); }
  const body = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (r.status === 403 && body?.detail === "Changement de mot de passe requis") { S.user.must_change = true; renderChangePwd(); throw new Error(body.detail); }
  if (!r.ok) throw new Error(body.detail || body || r.statusText);
  return body;
}
function modal(html, onOk, okLabel = "Enregistrer") {
  const d = $("#modal"), b = $("#modal-body");
  b.innerHTML = html + `<div class="act"><button value="cancel" formnovalidate>${onOk ? "Annuler" : "Fermer"}</button>${onOk ? `<button class="primary" value="ok">${esc(okLabel)}</button>` : ""}</div>`;
  b.onsubmit = async (ev) => {
    if (ev.submitter && ev.submitter.value === "cancel") return;
    ev.preventDefault();
    if (!onOk) return d.close();
    const btn = ev.submitter; if (btn) { btn.disabled = true; btn.innerHTML = `<span class="spin"></span> ${esc(okLabel)}`; }
    try { await onOk(new FormData(b), ev.submitter); d.close(); } catch (e) { toast(e.message, true); if (btn) { btn.disabled = false; btn.textContent = okLabel; } }
  };
  d.showModal();
  b.querySelector("input:not([type=hidden]),textarea,select")?.focus();
}
const critPill = (c) => `<span class="pill ${c === "Élevée" ? "p-crit" : c === "Moyenne" ? "p-warn" : "p-mute"}">${esc(c)}</span>`;
const PILL = { "Ouvert": "p-crit", "Justifié par comptable": "p-warn", "Validé": "p-ok", "Rejeté": "p-mute", "Complément demandé": "p-info", "Proposé": "p-mute",
  "Prêt pour revue": "p-warn", "Échue non réglée": "p-crit", "Réglée en retard": "p-warn", "Réglée dans le délai": "p-ok", "Ouverte non échue": "p-info",
  "Rapproché certain": "p-ok", "Rapproché probable à vérifier": "p-warn", "Terminé": "p-ok", "Visé": "p-ok", "En cours": "p-warn", "À faire": "p-mute" };
const stPill = (s) => `<span class="pill ${PILL[s] || (String(s).startsWith("Non") ? "p-crit" : "p-mute")}">${esc(s)}</span>`;
const gauge = (v, cls = "", label = "") => {
  const c = v >= 80 ? "var(--mint)" : v >= 50 ? "var(--saff)" : "var(--coral)";
  return `<div class="gauge ${cls}" style="--c:${c}" data-v="${v}"><b>${Math.round(v)}%${label ? `<small>${label}</small>` : ""}</b></div>`;
};
function animate(root = document) {
  requestAnimationFrame(() => {
    $$(".gauge[data-v]", root).forEach((g) => g.style.setProperty("--v", g.dataset.v));
    $$("[data-count]", root).forEach((el) => countUp(el));
    $$("[data-w]", root).forEach((el) => (el.style.width = el.dataset.w));
  });
}
function countUp(el) {
  const target = Number(el.dataset.count), fmtk = el.dataset.fmt || "k", d = 900, t0 = performance.now();
  if (matchMedia("(prefers-reduced-motion: reduce)").matches || !isFinite(target)) { el.textContent = fmtv(target, fmtk); return; }
  const step = (t) => { const k = Math.min(1, (t - t0) / d), e = 1 - Math.pow(1 - k, 3); el.textContent = fmtv(target * e, fmtk); if (k < 1) requestAnimationFrame(step); };
  requestAnimationFrame(step);
}
const fmtv = (v, f) => (f === "int" ? Math.round(v).toLocaleString("fr-FR").replace(/[\u202f\u00a0]/g, " ") : f === "pct" ? v.toFixed(1).replace(".", ",") + " %" : kdh(v));
const cnt = (v, f = "k") => `<b data-count="${Number(v) || 0}" data-fmt="${f}">${fmtv(0, f)}</b>`;
function tilt(root) {
  $$(".co", root).forEach((c) => {
    c.addEventListener("pointermove", (e) => {
      const r = c.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
      c.style.transform = `rotateX(${(0.5 - y) * 9}deg) rotateY(${(x - 0.5) * 11}deg) translateZ(6px)`;
      c.style.setProperty("--mx", x * 100 + "%"); c.style.setProperty("--my", y * 100 + "%");
    });
    c.addEventListener("pointerleave", () => (c.style.transform = ""));
  });
}
const stagger = (root) => $$(":scope > *", root).forEach((el, i) => el.style.setProperty("--i", i));

// ------------------------------- graphiques 2D ------------------------------
function spark(values, color = "var(--cyan)", h = 42) {
  if (!values.length) return `<svg class="spark"></svg>`;
  const w = 300, max = Math.max(...values, 1), min = Math.min(...values, 0), r = max - min || 1;
  const pts = values.map((v, i) => [values.length === 1 ? w / 2 : (i / (values.length - 1)) * w, h - 4 - ((v - min) / r) * (h - 8)]);
  const d = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ");
  const id = "g" + Math.random().toString(36).slice(2, 8);
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${color}" stop-opacity=".35"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs>
    <path d="${d} L${w} ${h} L0 ${h} Z" fill="url(#${id})"/><path d="${d}" fill="none" stroke="${color}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`;
}
function columns(data, { h = 170, color = "var(--cyan)", label = (d) => d.label, value = (d) => d.value, fmt = kdh } = {}) {
  const vals = data.map(value), max = Math.max(0, ...vals), min = Math.min(0, ...vals), span = max - min || 1;
  const w = 100 / Math.max(1, data.length), zero = (max / span) * h;
  return `<div class="colchart"><svg viewBox="0 0 100 ${h}" preserveAspectRatio="none" style="width:100%;height:${h}px;display:block;overflow:visible">
    <line x1="0" x2="100" y1="${zero}" y2="${zero}" stroke="rgba(160,185,255,.25)" stroke-width=".4" vector-effect="non-scaling-stroke"/>
    ${data.map((d, i) => { const v = vals[i], bh = Math.max((Math.abs(v) / span) * h, 0.6), y = v >= 0 ? zero - bh : zero;
      return `<rect data-tip="${esc(label(d))} : ${esc(fmt(v))}" x="${i * w + w * 0.18}" y="${y}" width="${w * 0.64}" height="${bh}" rx=".8" fill="${v < 0 ? "var(--coral)" : color}" opacity="${v ? 0.92 : 0.25}" style="transform-origin:center ${zero}px;animation:grow .9s ${i * 40}ms cubic-bezier(.2,.8,.2,1) both"/>`; }).join("")}</svg>
    <div class="collabels" style="grid-template-columns:repeat(${data.length},1fr)">${data.map((d) => `<span>${esc(label(d))}</span>`).join("")}</div></div>`;
}
function bindTips(root) {
  $$("[data-tip]", root).forEach((el) => {
    el.addEventListener("pointermove", (e) => tip(esc(el.dataset.tip), e));
    el.addEventListener("pointerleave", () => tip(null));
  });
}
const AGE_COL = { "Échu > 90 j": "#FF4D6A", "Échu 61–90 j": "#FF6B7A", "Échu 31–60 j": "#FF9A6B", "Échu 1–30 j": "#F5B841", "À échoir ≤ 7 j": "#4C8DFF", "À échoir 8–30 j": "#3DE0D0", "À échoir > 30 j": "#5BE49B" };

// ------------------------------- routage ----------------------------------
function nav(hash) { if (location.hash === hash) return route(); location.hash = hash; }
window.addEventListener("hashchange", () => route());
function killScenes() { S.scenes.forEach((s) => s.dispose && s.dispose()); S.scenes = []; tip(null); }
async function route(noVT) {
  const go = async () => {
    killScenes();
    if (!S.token) return renderLogin();
    if (S.user?.must_change) return renderChangePwd();
    const h = location.hash.replace(/^#\/?/, "");
    const p = h.split("/");
    if (p[0] === "s" && p[1]) {
      const eid = Number(p[1]);
      if (eid !== S.eid) { S.eid = eid; S.did = null; S.data = null; S.ech = {}; S.dossiers = []; }
      return renderEntity(p[2] || "dashboard");
    }
    if (p[0] === "config") return renderConfig();
    if (p[0] === "admin" && isAdmin()) return renderAdmin();
    return renderHome();
  };
  if (!noVT && document.startViewTransition && !matchMedia("(prefers-reduced-motion: reduce)").matches) document.startViewTransition(go);
  else await go();
}
function logout(remote = true) {
  if (remote && S.token) fetch("/api/logout", { method: "POST", headers: { Authorization: "Bearer " + S.token } }).catch(() => {});
  localStorage.removeItem("tok"); localStorage.removeItem("usr"); S.token = null; S.user = null; killScenes(); renderLogin();
}
async function dl(btn, url) {
  const old = btn.innerHTML; btn.disabled = true; btn.innerHTML = `<span class="spin"></span> Préparation…`;
  try {
    const r = await fetch(url, { headers: { Authorization: "Bearer " + S.token } });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    const name = (r.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "export";
    const a = document.createElement("a"); a.href = URL.createObjectURL(await r.blob()); a.download = name; document.body.appendChild(a); a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
  } catch (e) { toast(e.message, true); }
  btn.disabled = false; btn.innerHTML = old;
}
const ROLE_LAB = { ADMIN: "Administrateur", COMPTABLE: "Comptable", VERIFICATEUR: "Vérificateur" };
const isAdmin = () => S.user?.role === "ADMIN";

// ------------------------------- cadre ------------------------------------
function topbar(withMenu = false) {
  const n = S.rappels.reduce((a, r) => a + r.nb_rappels, 0);
  return `<header class="top">
    ${withMenu ? `<button class="icon" id="hamb" aria-label="Afficher ou masquer le menu">${ic("menu")}</button>` : ""}
    <a class="brand" onclick="nav('#/')"><img src="/static/logo.svg" alt=""><b>Akalim<span>Audit</span></b></a>
    <button class="search" onclick="openPalette()" aria-label="Rechercher">${ic("search")}<span class="t">Société, section…</span><span class="kbd">Ctrl K</span></button>
    <div class="sp"></div>
    <span class="sync" title="Import automatique du dossier comtpa">${S.sync?.dernier ? `<i class="dot"></i>Synchronisé ${ago(S.sync.dernier.date)}` : "Synchronisation…"}</span>
    ${canC() || isAdmin() ? `<button class="icon" onclick="syncNow(this)" title="Synchroniser maintenant">${ic("sync")}</button>` : ""}
    <button class="icon bell" onclick="toggleBell(event)" aria-label="Rappels d'échéances">${ic("bell")}${n ? `<em>${n > 99 ? "99+" : n}</em>` : ""}</button>
    <button class="icon theme-tg" onclick="toggleTheme()" title="${document.documentElement.dataset.theme === "dark" ? "Passer en fond clair" : "Passer en fond noir"}" aria-label="Changer de thème">${ic(document.documentElement.dataset.theme === "dark" ? "sun" : "moon")}</button>
    <button class="icon" onclick="nav('#/config')" title="Paramètres réglementaires">${ic("gear")}</button>
    <span class="who"><span class="avatar">${esc(S.user.username.slice(0, 2).toUpperCase())}</span><span class="t">${esc(S.user.username)} · ${ROLE_LAB[S.user.role] || ""}</span></span>
    <button class="icon" onclick="accountDialog()" title="Mon compte : changer mon mot de passe">${ic("key")}</button>
    ${isAdmin() ? `<button class="icon" onclick="nav('#/admin')" title="Utilisateurs et accès">${ic("users")}</button>` : ""}
    <button class="icon" onclick="logout()" title="Se déconnecter">${ic("logout")}</button>
  </header><div id="drop"></div>`;
}
function toggleBell(ev) {
  ev.stopPropagation();
  const d = $("#drop");
  if (d.innerHTML) { d.innerHTML = ""; return; }
  d.innerHTML = `<div class="drop glass"><header style="display:flex;justify-content:space-between;align-items:center;margin-bottom:.6rem"><h3>Rappels d'échéances</h3><span class="muted small">au ${dfr(new Date().toISOString())}</span></header>
    ${S.rappels.length ? S.rappels.map((r) => `<div class="rp" onclick="nav('#/s/${r.entity_id}/ech-${r.side}')"><div><b>${esc(r.code)}</b> <span class="muted small">${r.side === "clients" ? "créances à relancer" : "règlements à programmer"}</span><div class="small muted">${r.nb_rappels} facture(s) · échu ${kdh(r.echu)} · 7 j ${kdh(r.a_echoir_7j)}</div></div><span class="pill ${Number(r.echu) > 0 ? "p-crit" : "p-info"}">${r.nb_rappels}</span></div>`).join("")
      : `<p class="muted">Aucun rappel : rien d'échu ni d'échéance dans les 7 jours.</p>`}</div>`;
  document.addEventListener("click", function h(e) { if (!d.contains(e.target)) { d.innerHTML = ""; document.removeEventListener("click", h); } });
}
async function syncNow(btn) {
  btn.disabled = true; btn.innerHTML = `<span class="spin"></span>`;
  try {
    const r = await api("/api/import-auto", { method: "POST" });
    toast(r.importes.length ? `${r.importes.length} fichier(s) importé(s) depuis le dossier comtpa` : "Dossier à jour : aucun nouveau fichier");
    if (r.erreurs.length) toast(r.erreurs.map((e) => e.fichier.split(/[\\/]/).pop() + " : " + e.erreur).join(" ; "), true);
    await loadGlobals(true); route();
  } catch (e) { toast(e.message, true); btn.disabled = false; }
}
async function loadGlobals(force) {
  if (force || !S._g || Date.now() - S._g > 30000) {
    const [s, r] = await Promise.all([api("/api/import-auto").catch(() => null), api("/api/rappels").catch(() => [])]);
    S.sync = s; S.rappels = r; S._g = Date.now();
  }
}
const SECTIONS = [
  ["Vue d'ensemble", [["dashboard", "Tableau de bord", "dash"], ["afaire", "À faire", "alert"], ["guide", "Guide d'utilisation", "help"]]],
  ["TVA", [["tva-factures", "Contrôle des factures", "tva"], ["tva-declaration", "Déclaration mensuelle", "chart"], ["tva-verifiee", "Vérification équipe & EDI", "check"], ["tva-import", "Importations", "in"]]],
  ["Délais et échéances", [["delais", "Loi 69-21", "clock"], ["ech-clients", "Échéancier clients", "in"], ["ech-fournisseurs", "Échéancier fournisseurs", "out"], ["effets", "Effets (LCN)", "doc"]]],
  ["Trésorerie", [["banque-mensuel", "Rapprochement mensuel", "bank"], ["releves", "Relevés et brouillard", "bank"], ["caisse", "Caisse et découvert", "alert"]]],
  ["Comptabilité", [["qualite", "Qualité des écritures", "check"], ["paie", "Paie et charges sociales", "users"], ["situation", "Situation provisoire", "chart"]]],
  ["Clôture", [["cloture", "Checklist", "check"], ["regles", "Règles récurrentes", "rule"], ["audit", "Journal d'audit", "log"]]],
];
const ALIASES = { tva: "tva-factures", autres: "qualite", banque: "releves" };
function openPalette() {
  const d = $("#palette"), q = $("#palq"), l = $("#pall");
  const items = [...S.home.map((c) => ({ label: c.code, hint: "Société", h: `#/s/${c.id}/dashboard` })),
    ...(S.eid ? SECTIONS.flatMap(([, it]) => it.map(([k, lab]) => ({ label: lab, hint: S.data?.entite.code || "Section", h: `#/s/${S.eid}/${k}` }))) : []),
    { label: "Toutes les sociétés", hint: "Accueil", h: "#/" }, { label: "Paramètres réglementaires", hint: "Configuration", h: "#/config" }];
  let sel = 0;
  const draw = () => {
    const f = items.filter((i) => (i.label + " " + i.hint).toLowerCase().includes(q.value.toLowerCase())).slice(0, 30);
    sel = Math.min(sel, Math.max(0, f.length - 1));
    l.innerHTML = f.map((i, k) => `<li class="${k === sel ? "on" : ""}" data-h="${i.h}"><span>${esc(i.label)}</span><span class="muted small">${esc(i.hint)}</span></li>`).join("");
    $$("li", l).forEach((li) => (li.onclick = () => { d.close(); nav(li.dataset.h); }));
    return f;
  };
  q.value = ""; draw(); d.showModal(); q.focus();
  q.oninput = () => { sel = 0; draw(); };
  q.onkeydown = (e) => {
    const f = draw();
    if (e.key === "ArrowDown") { sel = Math.min(sel + 1, f.length - 1); draw(); e.preventDefault(); }
    if (e.key === "ArrowUp") { sel = Math.max(sel - 1, 0); draw(); e.preventDefault(); }
    if (e.key === "Enter" && f[sel]) { d.close(); nav(f[sel].h); }
  };
  d.onclick = (e) => { if (e.target === d) d.close(); };
}
document.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && S.token) { e.preventDefault(); openPalette(); } });

// ------------------------------- connexion ---------------------------------
async function renderLogin() {
  $("#app").innerHTML = `<div class="login"><div class="art" id="art"><div class="claim"><div class="lockup"><img src="/static/logo.svg" alt=""><h1>Akalim<span>Audit</span></h1></div>
    <p>TVA, délais de paiement Loi 69-21, échéanciers, banque et situation provisoire de toutes les sociétés du groupe, calculés sur vos Grand Livres Sage.</p>
    <p class="small dim">Survolez le globe pour le déformer, cliquez pour l'onde.</p></div></div>
    <div class="box"><form id="lf" class="glass"><h2>Connexion</h2>
      <label>Identifiant<input name="u" autocomplete="username" required></label>
      <label>Mot de passe<input name="p" type="password" autocomplete="current-password" required></label>
      <button class="primary">Se connecter</button><p class="small muted" style="margin:0">Accès Comptable ou Vérificateur selon votre profil.</p>
      <button type="button" class="small theme-tg" onclick="toggleTheme()" style="align-self:flex-start">${ic(document.documentElement.dataset.theme === "dark" ? "sun" : "moon")} ${document.documentElement.dataset.theme === "dark" ? "Fond clair" : "Fond noir"}</button></form></div></div>`;
  $("#lf").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    try {
      const r = await api("/api/login", { method: "POST", json: { username: f.get("u"), password: f.get("p") } });
      S.token = r.token; S.user = r.user; localStorage.setItem("tok", r.token); localStorage.setItem("usr", JSON.stringify(r.user));
      if (r.user.must_change) return renderChangePwd();
      nav(isAdmin() ? "#/admin" : "#/");
    } catch (er) { toast(er.message, true); }
  };
  try { const m = await import("/static/scene3d.js"); S.scenes.push(m.crystal($("#art"))); } catch (e) { console.warn("3D indisponible", e); }
}

// ------------------------------- accueil -----------------------------------
const cardStatus = (c) => (!c.kpis ? "none" : c.critiques_ouvertes > 0 ? "crit" : (c.anomalies_statuts?.["Ouvert"] || 0) > 0 ? "warn" : "ok");
async function renderHome() {
  const app = $("#app");
  app.innerHTML = topbar() + `<main class="wrap"><div class="hero"><div class="skel" style="height:420px"></div><div class="skel" style="height:420px"></div></div></main>`;
  try { [S.home] = await Promise.all([api("/api/entities"), loadGlobals()]); } catch (e) { toast(e.message, true); return; }
  const H = S.home;
  const sum = (k) => H.reduce((a, c) => a + Number(c.kpis?.[k] || 0), 0);
  const sumE = (side, k) => H.reduce((a, c) => a + Number(c.echeancier?.[side]?.[k] || 0), 0);
  const crit = H.reduce((a, c) => a + (c.critiques_ouvertes || 0), 0);
  let list = H.filter((c) => (!S.q || c.code.toLowerCase().includes(S.q.toLowerCase())) && (S.filter === "all" || cardStatus(c) === S.filter));
  const sorters = { crit: (a, b) => (b.critiques_ouvertes || 0) - (a.critiques_ouvertes || 0), nom: (a, b) => a.code.localeCompare(b.code),
    comp: (a, b) => (a.kpis?.completude || 0) - (b.kpis?.completude || 0), ca: (a, b) => Number(b.kpis?.chiffre_affaires || 0) - Number(a.kpis?.chiffre_affaires || 0),
    echu: (a, b) => Number(b.echeancier?.clients?.echu || 0) - Number(a.echeancier?.clients?.echu || 0) };
  list.sort(sorters[S.sort]);
  const rapTop = [...S.rappels].sort((a, b) => Number(b.echu) - Number(a.echu)).slice(0, 4);
  const cards = list.map((c) => {
    const k = c.kpis || {}, st = cardStatus(c), ec = c.echeancier?.clients || {}, ef = c.echeancier?.fournisseurs || {};
    const sts = c.anomalies_statuts || {}, tot = Object.values(sts).reduce((a, b) => a + b, 0) || 1;
    const seg = [["Ouvert", "var(--coral)"], ["Justifié par comptable", "var(--saff)"], ["Complément demandé", "var(--blue)"], ["Validé", "var(--mint)"], ["Rejeté", "var(--dim)"]];
    return `<article class="co glass" tabindex="0" data-h="#/s/${c.id}/dashboard"><div class="shine"></div>
      <span class="state">${st === "crit" ? `<span class="pill p-crit">${c.critiques_ouvertes} critiques</span>` : st === "warn" ? `<span class="pill p-warn">À justifier</span>` : st === "ok" ? `<span class="pill p-ok">Sous contrôle</span>` : ""}</span>
      <header>${gauge(k.completude || 0)}<div><h3>${esc(c.code)}</h3><div class="small muted">${c.periode ? "Arrêté au " + dfr(c.periode[1]) : "Aucune analyse"}</div></div></header>
      <div class="body">${c.kpis ? `${spark((c.serie || []).map((m) => Number(m.ca)), st === "crit" ? "var(--coral)" : "var(--cyan)")}
        <div class="ruler" title="Statut des anomalies">${seg.map(([s, col]) => sts[s] ? `<i style="width:${(sts[s] / tot) * 100}%;background:${col}"></i>` : "").join("")}</div>
        <dl class="kv"><dt>Chiffre d'affaires HT</dt><dd>${kdh(k.chiffre_affaires)}</dd>
          <dt>Résultat provisoire</dt><dd class="${Number(k.resultat_provisoire) < 0 ? "crit" : ""}">${kdh(k.resultat_provisoire)}</dd>
          <dt>Créances échues</dt><dd class="${Number(ec.echu) > 0 ? "warn" : ""}">${kdh(ec.echu)}</dd>
          <dt>Dettes fournisseurs échues</dt><dd class="${Number(ef.echu) > 0 ? "warn" : ""}">${kdh(ef.echu)}</dd>
          <dt>Amende Loi 69-21</dt><dd class="${Number(k.amende_6921) > 0 ? "crit" : ""}">${kdh(k.amende_6921)}</dd></dl>
        <div class="steps" title="Clôture : ${c.checklist_done}/${c.checklist_total}">${Array.from({ length: c.checklist_total || 6 }, (_, i) => `<i class="${i < c.checklist_done ? "d" : ""}"></i>`).join("")}</div>` : `<p class="muted small">Importez le Grand Livre pour lancer l'analyse.</p>`}</div>
      <footer><span>${c.dernier_import_gl ? "GL " + ago(c.dernier_import_gl.imported_at) : "—"}</span><span>${c.releve_importe ? "Relevé bancaire importé" : "Sans relevé bancaire"}</span></footer></article>`;
  }).join("");
  app.innerHTML = topbar() + `<main class="wrap">
    ${H.length ? `<section class="hero rise">
      <div class="stage glass" id="stage"><div class="over"><div><h1>Le groupe en un coup d'œil</h1><p class="muted" style="margin:.3rem 0 0">${H.length} sociétés · hauteur des colonnes = chiffre d'affaires · cliquez une colonne pour ouvrir la société</p></div></div>
        <div class="legend"><span><i style="background:var(--coral)"></i>Anomalies critiques</span><span><i style="background:var(--saff)"></i>À justifier</span><span><i style="background:var(--mint)"></i>Sous contrôle</span></div></div>
      <div class="side-stats">
        <div class="stat glass" style="--c:var(--coral)"><span>Anomalies critiques</span>${cnt(crit, "int")}<small>à traiter sur ${H.length} sociétés</small></div>
        <div class="stat glass" style="--c:var(--saff)"><span>Amendes Loi 69-21</span>${cnt(sum("amende_6921"))}<small>estimées, fournisseurs</small></div>
        <div class="stat glass" style="--c:var(--blue)"><span>Créances clients échues</span>${cnt(sumE("clients", "echu"))}<small>${kdh(sumE("clients", "a_echoir_7j"))} à échoir sous 7 j</small></div>
        <div class="stat glass" style="--c:var(--violet)"><span>Dettes fournisseurs échues</span>${cnt(sumE("fournisseurs", "echu"))}<small>${kdh(sumE("fournisseurs", "a_echoir_7j"))} à payer sous 7 j</small></div>
        <div class="stat glass wide" style="--c:var(--cyan)"><span>Rappels du jour</span>
          <div class="rappels-mini">${rapTop.map((r) => `<div class="rp" onclick="nav('#/s/${r.entity_id}/ech-${r.side}')"><span><strong>${esc(r.code)}</strong> <span class="muted small">${r.side === "clients" ? "relancer les clients" : "payer les fournisseurs"}</span></span><span class="small">${r.nb_rappels} · ${kdh(Number(r.echu) + Number(r.a_echoir_7j))}</span></div>`).join("") || `<span class="muted small">Aucun rappel aujourd'hui.</span>`}</div></div>
      </div></section>
    <div class="toolbar"><div><h2>Sociétés</h2><div class="small muted">CA cumulé ${kdh(sum("chiffre_affaires"))} · données ${S.sync?.dernier ? "synchronisées " + ago(S.sync.dernier.date) + " depuis " + esc(S.sync.dossiers?.[0] || "") : "en cours de synchronisation"}</div></div><div class="sp"></div>
      <div class="seg" role="group" aria-label="Filtrer">${[["all", "Toutes"], ["crit", "Critiques"], ["warn", "À justifier"], ["ok", "Sous contrôle"]].map(([k, l]) => `<button class="${S.filter === k ? "on" : ""}" data-f="${k}">${l}</button>`).join("")}</div>
      <label>Rechercher<input id="q" value="${esc(S.q)}" placeholder="Nom de société"></label>
      <label>Trier<select id="sort"><option value="crit">Anomalies critiques</option><option value="echu">Créances échues</option><option value="ca">Chiffre d'affaires</option><option value="comp">Complétude la plus faible</option><option value="nom">Nom</option></select></label>
      ${canC() ? `<button class="primary" onclick="importDialog()">${ic("upload")} Importer</button>` : ""}</div>
    <section class="grid rise" id="cards">${cards}</section>`
      : `<section class="glass empty"><h1>Bienvenue dans AkalimAudit</h1><p>Les Grand Livres du dossier comtpa sont importés automatiquement. ${S.sync?.dernier ? `Dernier passage ${ago(S.sync.dernier.date)} : ${S.sync.dernier.fichiers_vus} fichier(s) vus.` : "Premier passage en cours…"}</p>
        ${canC() ? `<button class="primary" onclick="syncNow(this)">${ic("sync")} Synchroniser maintenant</button> <button onclick="importDialog()">Importer des fichiers</button>` : ""}</section>`}
  </main>`;
  if (!H.length) { if (!S.sync?.dernier) setTimeout(() => location.hash.replace(/^#\/?/, "") === "" && renderHome(), 4000); return; }
  $("#sort").value = S.sort;
  $("#sort").onchange = (e) => { S.sort = e.target.value; renderHome(); };
  $("#q").oninput = (e) => { S.q = e.target.value; clearTimeout(S._qh); S._qh = setTimeout(renderHome, 260); };
  $$(".seg button[data-f]").forEach((b) => (b.onclick = () => { S.filter = b.dataset.f; renderHome(); }));
  $$(".co").forEach((c) => { c.onclick = () => nav(c.dataset.h); c.onkeydown = (e) => e.key === "Enter" && nav(c.dataset.h); });
  stagger($("#cards")); stagger($(".hero")); tilt(app); animate(app);
  try {
    const m = await import("/static/scene3d.js");
    const items = H.filter((c) => c.kpis).map((c) => ({ id: c.id, label: c.code, value: Math.max(Number(c.kpis.chiffre_affaires) || 0, 1), status: cardStatus(c), c }));
    S.scenes.push(m.skyline($("#stage"), items, {
      onPick: (it) => nav(`#/s/${it.id}/dashboard`),
      onHover: (it, ms) => tip(it ? `<b>${esc(it.label)}</b><br>CA ${kdh(it.c.kpis.chiffre_affaires)}<br>${it.c.critiques_ouvertes} anomalie(s) critique(s)<br>Complétude ${it.c.kpis.completude} %` : null, ms),
    }));
  } catch (e) { console.warn("3D indisponible", e); }
}
function importDialog() {
  modal(`<h2>Importer des fichiers</h2><p class="small muted">Les fichiers déposés dans le dossier comtpa sont importés automatiquement (Grand Livres « GL … » et relevés « Relevé … »). Utilisez ce formulaire pour un fichier situé ailleurs.</p>
    <label>Grand Livres Sage (.txt, .csv, .xlsx)<input type="file" name="files" multiple accept=".txt,.csv,.xlsx,.xls"></label>
    <label>ou chemin d'un dossier sur ce poste<input name="path" placeholder="C:\\Users\\...\\GL GROUP"></label>`,
    async (f) => {
      const files = f.getAll("files").filter((x) => x && x.size), path = (f.get("path") || "").trim();
      if (!files.length && !path) throw new Error("Choisissez des fichiers ou indiquez un dossier");
      let ok = 0; const ko = [];
      if (path) (await api("/api/import/dossier-local", { method: "POST", json: { path } })).forEach((x) => (x.ok ? ok++ : ko.push(`${x.fichier} : ${x.erreur}`)));
      for (const file of files) { const fd = new FormData(); fd.append("file", file); try { await api("/api/import/gl", { method: "POST", body: fd }); ok++; } catch (e) { ko.push(`${file.name} : ${e.message}`); } }
      toast(`${ok} fichier(s) importé(s)${ko.length ? ` — échecs : ${ko.join(" ; ")}` : ""}`, ko.length > 0);
      await loadGlobals(true); renderHome();
    }, "Importer et analyser");
}

// ------------------------------- société -----------------------------------
async function loadDossier(force) {
  if (!S.dossiers.length || force) S.dossiers = await api(`/api/entities/${S.eid}/dossiers`);
  if (!S.did) S.did = S.dossiers[0]?.id;
  if (S.did && (!S.data || force || S.data.dossier.id !== S.did)) { S.data = await api(`/api/dossiers/${S.did}`); S.ech = {}; }
}
async function getEch(side) { if (!S.ech[side]) S.ech[side] = await api(`/api/dossiers/${S.did}/echeancier?side=${side}`); return S.ech[side]; }
function counts(D) {
  const c = {};
  D.anomalies.filter(isOpenA).forEach((a) => (c[pageOf(a)] = (c[pageOf(a)] || 0) + 1));
  c.afaire = D.anomalies.filter(isOpenA).length || undefined;
  c["ech-clients"] = S.ech.clients?.resume.nb_rappels; c["ech-fournisseurs"] = S.ech.fournisseurs?.resume.nb_rappels;
  const br = D.brouillard.filter((d) => d.statut !== "Validé" && d.statut !== "Rejeté").length;
  if (br) c.releves = (c.releves || 0) + br;
  return c;
}
async function renderEntity(sec) {
  sec = ALIASES[sec] || sec;
  if (S._sec !== sec) { S.f = { crit: "", st: "", q: "", cat: "" }; S._sec = sec; }
  const app = $("#app");
  if (!S.data || S.data.entite.id !== S.eid) app.innerHTML = topbar(true) + `<div class="wrap"><div class="skel" style="height:240px;margin-bottom:1rem"></div><div class="skel" style="height:400px"></div></div>`;
  try { await Promise.all([loadDossier(), loadGlobals(), S.home.length ? null : api("/api/entities").then((h) => (S.home = h))]); await Promise.all([getEch("clients"), getEch("fournisseurs")]); }
  catch (e) { toast(e.message, true); return; }
  const D = S.data;
  if (!D) { app.innerHTML = topbar() + `<div class="wrap glass empty"><h2>Aucun dossier pour cette société</h2></div>`; return; }
  const k = D.resultat.kpis || {}, cs = counts(D);
  const navs = SECTIONS.map(([g, items]) => `<div class="grp">${g}</div>${items.map(([key, lab, icn]) => `<button class="nav ${sec === key ? "on" : ""}" onclick="nav('#/s/${S.eid}/${key}')" title="${lab}">${ic(icn)}<span>${lab}</span>${cs[key] ? `<span class="cnt ${key.startsWith("ech") ? "" : "c"}">${cs[key]}</span>` : ""}</button>`).join("")}`).join("");
  const label = SECTIONS.flatMap(([, i]) => i).find((x) => x[0] === sec)?.[1] || "";
  app.innerHTML = topbar(true) + `<div class="shell ${S.collapsed ? "collapsed" : ""}" id="shell">
    <aside class="side" aria-label="Sections">
      <div class="ent">${gauge(k.completude || 0)}<div style="min-width:0"><h2>${esc(D.entite.code)}</h2><div class="small muted">${esc(k.badge || "")}</div></div></div>
      <button class="nav" onclick="nav('#/')" title="Toutes les sociétés">${ic("home")}<span>Toutes les sociétés</span></button>
      ${navs}</aside><div class="scrim" onclick="$('#shell').classList.remove('open')"></div>
    <main class="main">
      <div class="sechead"><div><div class="crumb">${esc(D.entite.code)} › ${esc(SECTIONS.find(([, i]) => i.some((x) => x[0] === sec))?.[0] || "")}</div><h1>${esc(label)}</h1></div><div class="sp"></div>
        <select id="dsel" aria-label="Période">${S.dossiers.map((d) => `<option value="${d.id}" ${d.id === S.did ? "selected" : ""}>${esc(d.label)} · ${dfr(d.start)} → ${dfr(d.end)}</option>`).join("")}</select>
        <button class="small" onclick="newDossier()">Nouvelle période</button><button class="small" onclick="rerun(this)">${ic("sync")} Relancer l'analyse</button>
        <button class="small" onclick="dl(this,'/api/dossiers/${S.did}/export.xlsx')">${ic("doc")} Excel</button><button class="small" onclick="dl(this,'/api/dossiers/${S.did}/synthese.pdf')">${ic("doc")} PDF</button></div>
      ${helpBox(sec)}<section id="sec" class="rise"></section></main></div>`;
  $("#hamb").onclick = () => {
    const sh = $("#shell");
    if (innerWidth <= 980) sh.classList.toggle("open");
    else { S.collapsed = !S.collapsed; sh.classList.toggle("collapsed", S.collapsed); localStorage.setItem("side", S.collapsed ? "1" : "0"); }
  };
  $("#dsel").onchange = (e) => { S.did = Number(e.target.value); S.data = null; S.ech = {}; route(); };
  const el = $("#sec");
  const fn = { dashboard: secDashboard, afaire: secAFaire, guide: secGuide, "tva-factures": secTva, "tva-declaration": secTvaDecl, "tva-verifiee": secTvaVerif, "tva-import": secTvaImport,
    delais: secDelais, "ech-clients": (e, d) => secEch(e, d, "clients"), "ech-fournisseurs": (e, d) => secEch(e, d, "fournisseurs"), effets: secEffets,
    "banque-mensuel": secBanqueMensuel, releves: secBanque, caisse: secCaisse, qualite: secQualite, paie: secPaie,
    situation: secSituation, cloture: secCloture, regles: secRegles, audit: secAudit }[sec] || secDashboard;
  await fn(el, D);
  stagger(el); animate(app); bindTips(app);
}
async function rerun(btn) {
  btn.disabled = true; btn.innerHTML = `<span class="spin"></span> Analyse…`;
  try { S.data = await api(`/api/dossiers/${S.did}/analyse`, { method: "POST" }); S.ech = {}; toast("Analyse terminée"); } catch (e) { toast(e.message, true); }
  route();
}
function newDossier() {
  const y = (S.data?.dossier.end || "2026").slice(0, 4);
  modal(`<h2>Nouvelle période de contrôle</h2><label>Intitulé<input name="label" required placeholder="Ex. T4 ${y} ou Novembre ${y}"></label>
    <div class="cols"><label>Du<input type="date" name="start" required value="${y}-01-01"></label><label>Au<input type="date" name="end" required value="${S.data?.dossier.end || ""}"></label></div>`,
    async (f) => { const r = await api(`/api/entities/${S.eid}/dossiers`, { method: "POST", json: Object.fromEntries(f.entries()) }); S.did = r.id; S.data = null; await loadDossier(true); toast("Période créée et analysée"); route(); }, "Créer et analyser");
}
const tile = (label, valHtml, sub = "", color = "var(--cyan)", link = "") => `<div class="tile glass ${link ? "link" : ""}" ${link ? `onclick="nav('${link}')"` : ""}><i class="accent" style="--c:${color}"></i><span>${label}</span>${valHtml}${sub ? `<small>${sub}</small>` : ""}</div>`;
const agingBar = (e) => { const tot = e.tranches.reduce((a, t) => a + Number(t.montant), 0) || 1; return `<div class="aging">${e.tranches.map((t) => `<i data-w="${(Number(t.montant) / tot) * 100}%" style="width:0;background:${AGE_COL[t.tranche]}" data-tip="${esc(t.tranche)} : ${esc(kdh(t.montant))} (${t.nb})"></i>`).join("")}</div>`; };

async function secDashboard(el, D) {
  const R = D.resultat, k = R.kpis || {}, ec = S.ech.clients, ef = S.ech.fournisseurs;
  const serie = R.serie_mensuelle || [];
  const top = D.anomalies.filter((a) => a.criticite === "Élevée" && a.statut !== "Validé").slice(0, 6);
  const done = D.checklist.filter((s) => ["Terminé", "Visé"].includes(s.statut)).length;
  const secOf = pageOf, nOpen = D.anomalies.filter(isOpenA).length;
  el.innerHTML = `
  <div class="nextbar glass ${nOpen ? "" : "okb"}" onclick="nav('#/s/${S.eid}/afaire')">${ic(nOpen ? "alert" : "check")}<div><b>${nOpen ? `${nOpen} point(s) à traiter` : "Aucun point ouvert"}</b><span class="small muted">${nOpen ? "Ouvrez la liste « À faire » : chaque point est expliqué, avec l'action à mener." : "Vous pouvez avancer la checklist de clôture."}</span></div><span class="sp"></span><button class="small primary">${nOpen ? "Voir la liste" : "Clôture"}</button></div>
  <div class="dhero">
    <div class="glass g">${gauge(k.completude || 0, "xl", esc(k.badge || ""))}<p class="small muted" style="margin:.6rem 0 0;text-align:center">Indice de complétude</p></div>
    <div class="glass id"><span class="muted small">Arrêté au ${dfr(D.dossier.end)} · ${(k.ecritures_analysees || 0).toLocaleString("fr-FR")} écritures</span>
      <div class="disp" style="font-size:2.3rem;font-weight:600">${kdh(k.chiffre_affaires)}</div><span class="muted">chiffre d'affaires HT de la période</span>
      <div style="display:flex;gap:1.4rem;margin-top:.6rem;flex-wrap:wrap"><div><span class="small muted">Résultat avant impôt</span><div class="disp ${Number(k.resultat_provisoire) < 0 ? "crit" : "ok"}" style="font-size:1.25rem">${kdh(k.resultat_provisoire)}</div></div>
      <div><span class="small muted">Trésorerie à 30 j</span><div class="disp" style="font-size:1.25rem">${kdh(k.tresorerie_30j)}</div></div></div>
      <div class="stepper" style="margin-top:.8rem">${D.checklist.map((s) => `<span class="s ${["Terminé", "Visé"].includes(s.statut) ? "d" : ""}" title="${esc(s.label)} — ${esc(s.statut)}"><i>${s.step}</i></span>`).join("")}<span class="small muted">clôture ${done}/${D.checklist.length}</span></div></div>
    <div class="glass chart3d" id="m3d"><div class="cap">CA (cyan) et charges d'exploitation (violet) par mois — survolez une barre</div></div>
  </div>
  <div class="tiles">
    ${tile("Anomalies TVA", cnt(k.anomalies_tva, "int"), "contrôles PCG Maroc", "var(--coral)", `#/s/${S.eid}/tva-factures`)}
    ${tile("Déclarations TVA en écart", cnt(k.tva_ecarts_declaration || 0, "int"), "recalcul au régime de l'encaissement", "var(--coral)", `#/s/${S.eid}/tva-declaration`)}
    ${tile("Amende Loi 69-21", cnt(k.amende_6921), `${k.retards_fournisseurs || 0} factures hors délai`, "var(--saff)", `#/s/${S.eid}/delais`)}
    ${tile("Créances clients échues", cnt(ec.resume.echu), `${ec.resume.part_echue_pct.toString().replace(".", ",")} % de l'encours · ${ec.resume.nb_rappels} à relancer`, "var(--blue)", `#/s/${S.eid}/ech-clients`)}
    ${tile("Dettes fournisseurs échues", cnt(ef.resume.echu), `${kdh(ef.resume.a_echoir_7j)} à payer sous 7 j`, "var(--violet)", `#/s/${S.eid}/ech-fournisseurs`)}
    ${tile("Banque (GL 514x)", cnt(k.solde_banque_gl), k.solde_releve ? `relevé ${kdh(k.solde_releve)}` : "aucun relevé importé", "var(--cyan)", `#/s/${S.eid}/releves`)}
    ${tile("Mois bancaires à rapprocher", cnt(k.mois_a_rapprocher || 0, "int"), `${k.comptes_banque_sans_releve || 0} compte(s) sans relevé`, "var(--blue)", `#/s/${S.eid}/banque-mensuel`)}
    ${tile("Effets en circulation", cnt(k.effets_en_circulation || 0), "LCN remises non débitées", "var(--saff)", `#/s/${S.eid}/effets`)}
    ${tile("Caisse en négatif", cnt(k.caisse_crediteur_jours || 0, "int"), "jours — doit rester à 0", k.caisse_crediteur_jours ? "var(--coral)" : "var(--mint)", `#/s/${S.eid}/caisse`)}
    ${tile("Paie : échéances en défaut", cnt(k.social_a_traiter || 0, "int"), "CNSS, AMO, IR", "var(--violet)", `#/s/${S.eid}/paie`)}
    ${tile("Qualité des écritures", cnt(D.anomalies.filter((a) => pageOf(a) === "qualite" && isOpenA(a)).length, "int"), "numérotation, imputations, pièces", "var(--mint)", `#/s/${S.eid}/qualite`)}
  </div>
  <div class="cols">
    <div class="glass panel"><header><h2>Échéancier clients</h2><div class="sp"></div><button class="small" onclick="nav('#/s/${S.eid}/ech-clients')">Ouvrir</button></header>
      <div style="display:flex;gap:1.5rem;flex-wrap:wrap"><div><span class="small muted">Encours</span><div class="disp">${kdh(ec.resume.encours)}</div></div><div><span class="small muted">Échu</span><div class="disp warn">${kdh(ec.resume.echu)}</div></div><div><span class="small muted">À échoir 30 j</span><div class="disp">${kdh(ec.resume.a_echoir_30j)}</div></div></div>
      ${agingBar(ec)}<div class="toplist">${ec.tiers.slice(0, 4).map((t) => `<div class="ti" onclick="nav('#/s/${S.eid}/ech-clients')"><span class="pill ${Number(t.echu) > 0 ? "p-crit" : "p-info"}">${t.jours_max > 0 ? t.jours_max + " j" : "à échoir"}</span><p><b>${esc(t.tiers)}</b><br><span class="muted small">${t.nb} facture(s)</span></p><span class="num">${kdh(t.reste)}</span></div>`).join("") || `<p class="muted small">Aucune créance ouverte.</p>`}</div></div>
    <div class="glass panel"><header><h2>Échéancier fournisseurs</h2><div class="sp"></div><button class="small" onclick="nav('#/s/${S.eid}/ech-fournisseurs')">Ouvrir</button></header>
      <div style="display:flex;gap:1.5rem;flex-wrap:wrap"><div><span class="small muted">Encours</span><div class="disp">${kdh(ef.resume.encours)}</div></div><div><span class="small muted">Échu</span><div class="disp warn">${kdh(ef.resume.echu)}</div></div><div><span class="small muted">À payer 30 j</span><div class="disp">${kdh(ef.resume.a_echoir_30j)}</div></div></div>
      ${agingBar(ef)}<div class="toplist">${ef.tiers.slice(0, 4).map((t) => `<div class="ti" onclick="nav('#/s/${S.eid}/ech-fournisseurs')"><span class="pill ${Number(t.echu) > 0 ? "p-crit" : "p-info"}">${t.jours_max > 0 ? t.jours_max + " j" : "à échoir"}</span><p><b>${esc(t.tiers)}</b><br><span class="muted small">${t.nb} facture(s) · amende ${kdh(t.amende_estimee)}</span></p><span class="num">${kdh(t.reste)}</span></div>`).join("") || `<p class="muted small">Aucune dette ouverte.</p>`}</div></div>
  </div>
  <div class="cols">
    <div class="glass panel"><header><h2>Points critiques à traiter</h2></header><div class="toplist">${top.map((a) => `<div class="ti" onclick="nav('#/s/${S.eid}/${secOf(a)}')">${critPill(a.criticite)}<p>${msg(a.message)}</p>${stPill(a.statut)}</div>`).join("") || `<p class="muted">Aucun point critique ouvert.</p>`}</div></div>
    <div class="glass panel"><header><h2>Trésorerie prévisionnelle</h2><div class="sp"></div><span class="src">${esc(R.tresorerie?.source_solde || "")}</span></header>
      ${columns((R.tresorerie?.horizons || []).map((h) => ({ label: h.horizon, value: Number(h.solde_projete) })), { color: "var(--cyan)" })}
      <p class="small muted">Départ ${dh(R.tresorerie?.solde_depart)} au ${dfr(R.tresorerie?.date_reference)}, échus inclus dans le premier horizon.</p></div>
  </div>`;
  try {
    const m = await import("/static/scene3d.js");
    if (serie.length) S.scenes.push(m.monthBars($("#m3d"), serie.map((s) => ({ mois: s.mois, ca: Number(s.ca), charges: Number(s.charges) })),
      [{ key: "ca", label: "Chiffre d'affaires", color: "cyan" }, { key: "charges", label: "Charges d'exploitation", color: "violet" }],
      { onHover: (it, ms) => tip(it ? `<b>${mlab(it.mois)} ${it.mois.slice(0, 4)}</b><br>${esc(it.serie)} : ${kdh(it.valeur)}` : null, ms) }));
  } catch (e) { console.warn(e); }
}

// ------------------------------- anomalies -----------------------------------
function anomalyTable(list) {
  if (!list.length) return `<div class="glass empty"><p>Aucune anomalie ne correspond aux filtres.</p></div>`;
  return `<div class="tablewrap"><table><thead><tr><th>Criticité</th><th>Contrôle</th><th>Constat</th><th>Statut</th><th></th></tr></thead><tbody>
  ${list.slice(0, 800).map((a) => `<tr class="click" onclick="toggleDet(${a.id})"><td>${critPill(a.criticite)}</td><td><b>${esc(a.titre || a.categorie)}</b><div class="small dim">${esc(a.code)}</div></td>
    <td>${msg(a.message)}${a.justification ? `<div class="small warn">Justification : ${esc(a.justification)}</div>` : ""}${a.commentaire_verif ? `<div class="small" style="color:#8FB6FF">Vérificateur : ${esc(a.commentaire_verif)}</div>` : ""}</td>
    <td>${stPill(a.statut)}</td><td onclick="event.stopPropagation()" style="white-space:nowrap">${anomalyActions(a)}</td></tr>
    <tr id="det${a.id}" class="det" hidden><td colspan="5">${a.pourquoi ? `<div class="why2"><p><b>Pourquoi c'est important :</b> ${esc(a.pourquoi)}</p><p><b>Que faire :</b> ${esc(a.que_faire)}</p></div>` : ""}${detailHtml(a.details)}</td></tr>`).join("")}</tbody></table></div>
    ${list.length > 800 ? `<p class="small muted">800 premières lignes sur ${list.length} — affinez ou exportez en Excel.</p>` : ""}`;
}
function detailHtml(d) {
  if (!d) return "";
  const rows = Object.entries(d).filter(([k]) => !["lignes", "reglements"].includes(k)).map(([k, v]) => `<b>${esc(k)}</b> ${esc(typeof v === "object" ? JSON.stringify(v) : v)}`).join(" &nbsp;·&nbsp; ");
  return `<pre>${rows}${d.lignes ? `\nLignes du Grand Livre : ${esc(d.lignes.join(", "))}` : ""}</pre>`;
}
function toggleDet(id) { const r = $("#det" + id); if (r) r.hidden = !r.hidden; }
function anomalyActions(a) {
  if (canC()) return a.statut === "Validé" ? "" : `<button class="small" onclick="justify(${a.id})">Justifier</button>`;
  return `<button class="small good" onclick="decide(${a.id},'Validé')">Valider</button> <button class="small" onclick="decide(${a.id},'Complément demandé')">Complément</button> <button class="small bad" onclick="decide(${a.id},'Rejeté')">Rejeter</button>`;
}
function justify(id) {
  const a = S.data.anomalies.find((x) => x.id === id);
  modal(`<h2>Justifier l'anomalie</h2><p class="small">${msg(a.message)}</p>
    <label>Justification (conservée dans le journal d'audit)<textarea name="t" rows="3" required>${esc(a.justification || "")}</textarea></label>
    <label style="flex-direction:row;align-items:center;gap:.5rem;color:var(--text)"><input type="checkbox" name="rule"> Mémoriser comme règle récurrente pour cette société</label>
    <label>Motif de la règle (texte cherché dans le libellé ou le compte)<input name="motif" value="${esc((a.details?.libelle || a.details?.compte || "").split(" ").slice(-2).join(" "))}"></label>`,
    async (f) => {
      await api(`/api/anomalies/${id}`, { method: "PATCH", json: { statut: "Justifié par comptable", texte: f.get("t") } });
      if (f.get("rule")) { await api("/api/rules", { method: "POST", json: { entity_id: S.eid, type: "justification", code: a.code, motif: f.get("motif"), justification: f.get("t") } }); toast("Justifiée — règle récurrente créée"); }
      else toast("Anomalie justifiée");
      a.statut = "Justifié par comptable"; a.justification = f.get("t"); route();
    });
}
function decide(id, st) {
  const a = S.data.anomalies.find((x) => x.id === id);
  const go_ = async (txt) => { await api(`/api/anomalies/${id}`, { method: "PATCH", json: { statut: st, texte: txt } }); a.statut = st; a.commentaire_verif = txt; toast(`Anomalie : ${st}`); route(); };
  if (st === "Validé") return go_(null).catch((e) => toast(e.message, true));
  modal(`<h2>${st === "Rejeté" ? "Rejeter la justification" : "Demander un complément"}</h2><p class="small">${msg(a.message)}</p><label>Commentaire au comptable<textarea name="t" rows="3" required></textarea></label>`,
    (f) => go_(f.get("t")), st === "Rejeté" ? "Rejeter" : "Envoyer la demande");
}
function anomalyBlock(el, D, pred, cats) {
  const draw = () => {
    const q = S.f.q.toLowerCase();
    const list = D.anomalies.filter((a) => pred(a) && (!S.f.cat || (a.titre || a.categorie) === S.f.cat) && (!S.f.crit || a.criticite === S.f.crit) && (!S.f.st || a.statut === S.f.st) && (!q || (a.message + a.code).toLowerCase().includes(q)));
    $("#atab", holder).innerHTML = `<p class="small muted">${list.length} point(s) — cliquez une ligne pour l'explication et les écritures concernées.</p>${anomalyTable(list)}`;
  };
  const sel = (id, label, vals, cur) => `<label>${label}<select id="${id}"><option value="">Tous</option>${vals.map((v) => `<option ${v === cur ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>`;
  const holder = document.createElement("div");
  holder.className = "glass panel";
  holder.innerHTML = `<header><h2>Points de contrôle de cette page</h2></header><div class="filters">${cats ? sel("fcat", "Contrôle", [...new Set(D.anomalies.filter(pred).map((a) => a.titre || a.categorie))].sort(), S.f.cat) : ""}${sel("fcrit", "Criticité", ["Élevée", "Moyenne", "Faible"], S.f.crit)}
    ${sel("fst", "Statut", ["Ouvert", "Justifié par comptable", "Complément demandé", "Validé", "Rejeté"], S.f.st)}<label>Rechercher<input id="fq" value="${esc(S.f.q)}" placeholder="Tiers, pièce, code…"></label></div><div id="atab"></div>`;
  el.appendChild(holder);
  [["fcat", "cat"], ["fcrit", "crit"], ["fst", "st"]].forEach(([id, k]) => { const e = $("#" + id, holder); if (e) e.onchange = () => { S.f[k] = e.value; draw(); }; });
  $("#fq", holder).oninput = (e) => { S.f.q = e.target.value; clearTimeout(S._fh); S._fh = setTimeout(draw, 280); };
  draw();
}
let _rules = null;
async function getRules() { if (!_rules) _rules = (await api("/api/config")).rules; return _rules; }

async function secTva(el, D) {
  const R = D.resultat, rows = R.tva_mensuelle || [], rules = await getRules();
  const list = D.anomalies.filter((a) => pageOf(a) === "tva-factures");
  const byCode = {}; list.forEach((a) => (byCode[a.code] = (byCode[a.code] || 0) + 1));
  const lib = { TVA_TAUX_INCOHERENT: "Taux incohérent", TVA_ACHAT_SANS_TVA: "Achat sans TVA", TVA_VENTE_SANS_TVA: "Vente sans TVA", TVA_IMMO_SUR_34552: "Immobilisation en 34552",
    TVA_AVOIR_SANS_TVA: "Avoir sans TVA", TVA_SENS_INCOHERENT: "Sens incohérent", TVA_SOLDE_INVERSE: "Solde inversé", TVA_CREDIT_REPORT_ECART: "Report crédit TVA",
    TVA_OD_ISOLEE: "OD isolée", TVA_DEDUITE_NON_REGLEE: "Déduite non réglée", TVA_DEDUCTION_ANTICIPEE: "Déduction anticipée", TVA_BASE_PARTIELLE: "Base partielle" };
  const cols = [["tva_facturee", "TVA facturée"], ["tva_facturee_encaissee_ou_regul", "Facturée soldée / régul."], ["tva_recuperable_comptabilisee", "Récupérable sur achats"],
    ["tva_recuperable_deduite_ou_regul", "Récupérable déduite"], ["credit_tva_constitue", "Crédit constitué"], ["credit_tva_impute", "Crédit imputé"], ["tva_due", "TVA due 4456"]];
  el.innerHTML = `<div class="tiles">${Object.entries(byCode).sort((a, b) => b[1] - a[1]).map(([c, n]) => `<div class="tile glass link" onclick="S.f.q='${c}';route()"><i class="accent" style="--c:var(--coral)"></i><span>${esc(lib[c] || c)}</span>${cnt(n, "int")}</div>`).join("") || tile("Anomalies TVA", "<b>0</b>", "aucune", "var(--mint)")}</div>
  <div class="cols"><div class="glass panel"><header><h2>TVA facturée et récupérable par mois</h2></header>
    ${columns(rows.map((m) => ({ label: mlab(m.mois), value: Number(m.tva_facturee || 0) })), { color: "var(--cyan)", h: 150 })}
    ${columns(rows.map((m) => ({ label: mlab(m.mois), value: Number(m.tva_recuperable_comptabilisee || 0) })), { color: "var(--violet)", h: 120 })}
    <p class="small muted"><span style="color:var(--cyan)">■</span> TVA facturée sur ventes · <span style="color:var(--violet)">■</span> TVA récupérable sur achats</p></div>
  <div class="glass panel"><header><h2>Référentiel appliqué</h2></header><p class="note">Comptes surveillés : 3455x (34551 immobilisations, 34552 charges), 3456 crédit de TVA, 4455 TVA facturée, 4456 TVA due. Régime de déduction : ${esc(rules.tva.regime_deduction)} (droit à déduction dans le mois du paiement).</p>
    <div class="tablewrap" style="max-height:300px"><table><thead><tr><th>Mois</th>${cols.map(([, l]) => `<th class="n">${l}</th>`).join("")}</tr></thead><tbody>${rows.map((m) => `<tr><td>${mlab(m.mois)} ${m.mois.slice(0, 4)}</td>${cols.map(([c]) => `<td class="n">${money(m[c] || 0)}</td>`).join("")}</tr>`).join("")}</tbody></table></div></div></div>`;
  anomalyBlock(el, D, (a) => pageOf(a) === "tva-factures", false);
}
async function secAutres(el, D) {
  const pred = (a) => !["TVA", "Loi 69-21"].includes(a.categorie);
  const list = D.anomalies.filter(pred), cats = {}; list.forEach((a) => (cats[a.categorie] = (cats[a.categorie] || 0) + 1));
  el.innerHTML = `<div class="tiles">${Object.entries(cats).map(([c, n]) => `<div class="tile glass link" onclick="S.f.cat='${esc(c)}';route()"><i class="accent" style="--c:var(--saff)"></i><span>${esc(c)}</span>${cnt(n, "int")}</div>`).join("") || tile("Autres anomalies", "<b>0</b>", "rien à signaler", "var(--mint)")}</div>
  <p class="note">Qualité du Grand Livre (pièces scindées ou déséquilibrées, doublons), opérations bancaires non comptabilisées et écarts de rapprochement.</p>`;
  anomalyBlock(el, D, pred, true);
}

// ------------------------------- délais de paiement ---------------------------
async function secDelais(el, D) {
  const R = D.resultat, side = R.loi6921?.[S.side] || { rows: [], summary: {} }, s = side.summary, rules = await getRules();
  const q = S.l6.q.toLowerCase();
  const rows = side.rows.filter((r) => (!S.l6.st || r.statut === S.l6.st) && (!q || (r.tiers + " " + r.libelle + " " + r.compte).toLowerCase().includes(q)))
    .sort((a, b) => Number(b.amende_totale) - Number(a.amende_totale) || b.jours_retard - a.jours_retard);
  const y = Number(D.dossier.end.slice(0, 4));
  el.innerHTML = `<div class="filters"><div class="seg"><button class="${S.side === "fournisseurs" ? "on" : ""}" onclick="S.side='fournisseurs';route()">Fournisseurs — amende due par la société</button><button class="${S.side === "clients" ? "on" : ""}" onclick="S.side='clients';route()">Clients — délais accordés</button></div></div>
  <div class="tiles">${tile("Factures suivies", cnt(s.nb_factures, "int"))}${tile("Hors délai", cnt(s.nb_retard, "int"), `dont ${s.nb_echues_non_reglees} échues non réglées`, "var(--coral)")}
    ${tile("Réglé hors délai", cnt(s.regle_hors_delai), "", "var(--saff)")}${tile("Échu non réglé", cnt(s.echu_non_regle), "", "var(--coral)")}
    ${tile(S.side === "fournisseurs" ? "Amende estimée" : "Amende théorique du client", cnt(s.amende_totale), "Trésor public", "var(--saff)")}${tile("Délai moyen de règlement", `<b>${s.delai_moyen_reglement_jours ?? "—"} j</b>`, `légal ${rules.loi_69_21.delai_defaut_jours} j, plafond ${rules.loi_69_21.plafond_conventionnel_jours} j`, "var(--blue)")}</div>
  <p class="note">Amende = taux directeur BAM à la fin du 1er mois de retard + ${rules.loi_69_21.majoration_mois_supplementaire_pct} % par mois ou fraction supplémentaire, sur le TTC réglé hors délai ou échu non réglé. Sans date d'échéance dans l'export Sage, l'échéance = date de pièce + délai ; pour les reports à-nouveau, le retard calculé est un minimum.</p>
  <div class="glass panel"><div class="filters"><label>Statut<select id="l6st"><option value="">Tous</option>${["Échue non réglée", "Réglée en retard", "Ouverte non échue", "Réglée dans le délai"].map((x) => `<option ${x === S.l6.st ? "selected" : ""}>${x}</option>`).join("")}</select></label>
    <label>Rechercher<input id="l6q" value="${esc(S.l6.q)}" placeholder="Tiers, facture, compte"></label>
    ${S.side === "fournisseurs" ? `<label>État préparatoire trimestriel<span style="display:flex;gap:.4rem"><select id="qy"><option>${y}</option><option>${y - 1}</option></select><select id="qt"><option value="1">T1</option><option value="2">T2</option><option value="3">T3</option><option value="4">T4</option></select><button onclick="quarter()">Afficher</button></span></label>` : ""}</div>
    <div id="qres"></div>
    <div class="tablewrap"><table><thead><tr><th>Tiers</th><th>Facture</th><th>Date</th><th>Échéance</th><th class="n">TTC</th><th class="n">Reste</th><th class="n">Jours</th><th class="n">Mois</th><th class="n">Amende</th><th>Statut</th></tr></thead><tbody>
    ${rows.slice(0, 1500).map((r, i) => `<tr class="click" onclick="toggleDet('l${i}')"><td>${esc(r.tiers)}<div class="small dim">${esc(r.compte)}</div></td><td>${esc(r.libelle)}${r.partiel ? ` <span class="src">partiel</span>` : ""}${r.exclu_petite_facture ? ` <span class="src">exclue</span>` : ""}</td>
      <td>${dfr(r.date_facture)}</td><td>${dfr(r.echeance)}</td><td class="n">${money(r.ttc)}</td><td class="n">${money(r.reste)}</td><td class="n">${r.jours_retard || ""}</td><td class="n">${r.mois_retard || ""}</td><td class="n ${Number(r.amende_totale) ? "warn" : ""}">${Number(r.amende_totale) ? money(r.amende_totale) : ""}</td><td>${stPill(r.statut)}</td></tr>
      <tr id="detl${i}" class="det" hidden><td colspan="10">Base d'échéance : ${esc(r.base_echeance)} · lettrage ${esc(r.lettrage || "aucun")}${r.collectif ? " · compte collectif" : ""}<br>
      ${r.reglements.length ? r.reglements.map((g) => `Règlement du ${dfr(g.date)} : ${money(g.montant)} DH${g.jours_retard ? ` — ${g.jours_retard} j de retard, ${g.mois} mois, taux ${g.taux_pct.replace(".", ",")} %, amende ${money(g.amende)} DH` : " — dans le délai"}`).join("<br>") : "Aucun règlement rattaché"}
      ${Number(r.amende_estimee_ouverte) ? `<br>Reste échu : amende estimée à date ${money(r.amende_estimee_ouverte)} DH` : ""}</td></tr>`).join("")}</tbody></table></div></div>`;
  $("#l6st").onchange = (e) => { S.l6.st = e.target.value; route(); };
  $("#l6q").oninput = (e) => { S.l6.q = e.target.value; clearTimeout(S._lh); S._lh = setTimeout(route, 400); };
  if (D.anomalies.some((a) => pageOf(a) === "delais")) anomalyBlock(el, D, (a) => pageOf(a) === "delais", false);
}
async function quarter() {
  const y = $("#qy").value, t = $("#qt").value;
  const rows = await api(`/api/dossiers/${S.did}/loi6921/trimestre?annee=${y}&trimestre=${t}`);
  const tot = rows.reduce((a, r) => a + Number(r.amende), 0);
  $("#qres").innerHTML = `<div class="glass panel"><h3>État préparatoire T${t} ${y} — ${rows.length} ligne(s), amende ${dh(tot)}</h3><div class="tablewrap" style="max-height:40vh;margin-top:.6rem"><table><thead><tr><th>Tiers</th><th>Facture</th><th>Nature</th><th>Échéance</th><th>Règlement</th><th class="n">Montant</th><th class="n">Mois</th><th class="n">Amende</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td>${esc(r.tiers)}</td><td>${esc(r.libelle)}</td><td>${esc(r.nature)}</td><td>${dfr(r.echeance)}</td><td>${dfr(r.date_reglement)}</td><td class="n">${money(r.montant)}</td><td class="n">${r.mois_retard}</td><td class="n">${money(r.amende)}</td></tr>`).join("")}</tbody></table></div></div>`;
}

// ------------------------------- échéanciers ---------------------------------
async function secEch(el, D, side) {
  const e = await getEch(side), r = e.resume, cli = side === "clients";
  const tr = S.eq.tranche, q = S.eq.q.toLowerCase();
  const fact = e.factures.filter((i) => (!tr || i.tranche === tr) && (!q || (i.tiers + " " + i.libelle + " " + i.compte).toLowerCase().includes(q)));
  el.innerHTML = `<div class="tiles">
    ${tile("Encours", cnt(r.encours), `${r.nb_factures} facture(s) ouvertes`, "var(--cyan)")}
    ${tile("Échu", cnt(r.echu), `${String(r.part_echue_pct).replace(".", ",")} % de l'encours · retard moyen ${r.retard_moyen_pondere_jours} j`, "var(--coral)")}
    ${tile(cli ? "À encaisser sous 7 j" : "À payer sous 7 j", cnt(r.a_echoir_7j), "", "var(--saff)")}
    ${tile(cli ? "À encaisser sous 30 j" : "À payer sous 30 j", cnt(r.a_echoir_30j), "", "var(--blue)")}
    ${tile(cli ? "Relances à faire" : "Règlements à programmer", cnt(r.nb_rappels, "int"), `référence ${dfr(e.date_reference)}`, "var(--violet)")}</div>
  <div class="glass panel"><header><h2>Antériorité</h2><div class="sp"></div><span class="small muted">cliquez une tranche pour filtrer</span></header>${agingBar(e)}
    <div class="blist">${e.tranches.map((t) => `<div class="bk ${tr === t.tranche ? "on" : ""}" style="--c:${AGE_COL[t.tranche]}" data-t="${esc(t.tranche)}"><span>${esc(t.tranche)}</span><b style="color:${AGE_COL[t.tranche]}">${kdh(t.montant)}</b><small>${t.nb} facture(s)</small></div>`).join("")}</div></div>
  <div class="cols"><div class="glass panel"><header><h2>Rappels ${cli ? "de relance" : "de paiement"}</h2><div class="sp"></div><span class="small muted">échus et échéances à 7 jours, hors tiers relancés depuis moins de 15 jours</span></header>
      <div class="rcards">${groupRappels(e).slice(0, 12).map((g) => `<div class="rc" style="--c:${g.jours > 60 ? "var(--coral)" : g.jours > 0 ? "var(--saff)" : "var(--blue)"}"><h3>${esc(g.tiers)}</h3><div class="small muted">${esc(g.compte)} · ${g.items.length} facture(s) · ${g.jours > 0 ? `retard max ${g.jours} j` : `échéance dans ${-g.jours} j`}</div>
        <div class="amt">${dh(g.total)}</div>${g.derniere ? `<div class="small dim">Dernière relance le ${dfr(g.derniere)}</div>` : ""}
        <div class="act"><button class="small primary" onclick="relance('${side}','${esc(g.compte)}')">${ic(cli ? "mail" : "clock")} ${cli ? "Préparer la relance" : "Préparer le rappel"}</button></div></div>`).join("") || `<p class="muted">Aucun rappel à faire aujourd'hui.</p>`}</div></div>
    <div class="glass panel"><header><h2>Calendrier des ${cli ? "encaissements" : "décaissements"}</h2><div class="sp"></div><span class="small muted">12 prochaines semaines</span></header>
      ${e.semaines.some((w) => Number(w.montant)) ? columns(e.semaines.map((w) => ({ label: dfr(w.semaine).slice(0, 5), value: Number(w.montant) })), { color: cli ? "var(--cyan)" : "var(--violet)", h: 190 })
        : `<div class="empty" style="padding:2rem"><p>Aucune échéance à venir sur les 12 prochaines semaines : tout l'encours ${cli ? "client" : "fournisseur"} est déjà échu.</p></div>`}
      <p class="small muted">Montant restant dû par semaine d'échéance (lundi). L'échu n'apparaît pas ici : il est en tête de l'antériorité.</p></div></div>
  <div class="glass panel"><header><h2>Par ${cli ? "client" : "fournisseur"}</h2></header><div class="tablewrap" style="max-height:44vh"><table><thead><tr><th>${cli ? "Client" : "Fournisseur"}</th><th class="n">Factures</th><th class="n">Reste dû</th><th class="n">Dont échu</th><th>Plus ancienne échéance</th><th class="n">Jours</th>${cli ? "" : `<th class="n">Amende estimée</th>`}<th>Dernière relance</th><th></th></tr></thead><tbody>
    ${e.tiers.map((t) => `<tr><td><b>${esc(t.tiers)}</b><div class="small dim">${esc(t.compte)}</div></td><td class="n">${t.nb}</td><td class="n">${money(t.reste)}</td><td class="n ${Number(t.echu) ? "warn" : ""}">${money(t.echu)}</td><td>${dfr(t.plus_ancienne_echeance)}</td><td class="n">${t.jours_max > 0 ? t.jours_max : ""}</td>${cli ? "" : `<td class="n">${Number(t.amende_estimee) ? money(t.amende_estimee) : ""}</td>`}<td>${dfr(t.derniere_relance)}</td>
      <td><button class="small" onclick="relance('${side}','${esc(t.compte)}')">${cli ? "Relancer" : "Rappel"}</button></td></tr>`).join("")}</tbody></table></div></div>
  <div class="glass panel"><header><h2>Factures ouvertes</h2><div class="sp"></div><label>Rechercher<input id="eqq" value="${esc(S.eq.q)}" placeholder="Tiers, facture"></label>${tr ? `<button class="small" onclick="S.eq.tranche='';route()">${ic("x")} ${esc(tr)}</button>` : ""}</header>
    <div class="tablewrap"><table><thead><tr><th>Échéance</th><th>Tiers</th><th>Facture</th><th class="n">TTC</th><th class="n">Reste dû</th><th class="n">Jours</th><th>Tranche</th><th>Relance</th></tr></thead><tbody>
    ${fact.slice(0, 1200).map((i) => `<tr><td>${dfr(i.echeance)}</td><td>${esc(i.tiers)}<div class="small dim">${esc(i.compte)}</div></td><td>${esc(i.libelle)}<div class="small dim">facture du ${dfr(i.date_facture)}</div></td><td class="n">${money(i.ttc)}</td><td class="n">${money(i.reste)}</td>
      <td class="n" style="color:${i.jours > 0 ? AGE_COL[i.tranche] : "inherit"}">${i.jours > 0 ? "+" + i.jours : i.jours}</td><td><span class="pill" style="color:${AGE_COL[i.tranche]};border-color:${AGE_COL[i.tranche]}55;background:${AGE_COL[i.tranche]}18">${esc(i.tranche)}</span></td>
      <td>${i.rappel_du ? `<span class="pill p-warn">à faire</span>` : i.derniere_relance ? `<span class="small muted">${dfr(i.derniere_relance)}</span>` : ""}</td></tr>`).join("")}</tbody></table></div></div>
  ${e.historique_relances.length ? `<div class="glass panel"><header><h2>Historique des relances</h2></header><div class="tablewrap" style="max-height:30vh"><table><thead><tr><th>Date</th><th>Tiers</th><th>Canal</th><th>Note</th><th>Par</th></tr></thead><tbody>
    ${dedupRel(e.historique_relances).map((h) => `<tr><td>${dfr(h.date)}</td><td>${esc(h.compte)}</td><td>${esc(h.canal)}</td><td>${esc(h.note || "")}</td><td>${esc(h.username)}</td></tr>`).join("")}</tbody></table></div></div>` : ""}`;
  $$(".bk", el).forEach((b) => (b.onclick = () => { S.eq.tranche = S.eq.tranche === b.dataset.t ? "" : b.dataset.t; route(); }));
  $("#eqq").oninput = (ev) => { S.eq.q = ev.target.value; clearTimeout(S._eh); S._eh = setTimeout(route, 400); };
}
function dedupRel(h) { const seen = new Set(); return h.filter((r) => { const k = r.created + r.compte; if (seen.has(k)) return false; seen.add(k); return true; }); }
function groupRappels(e) {
  const g = {};
  e.rappels.forEach((i) => { const x = (g[i.compte] ||= { compte: i.compte, tiers: i.tiers, items: [], total: 0, jours: -999, derniere: i.derniere_relance }); x.items.push(i); x.total += Number(i.reste); x.jours = Math.max(x.jours, i.jours); });
  return Object.values(g).sort((a, b) => b.jours - a.jours || b.total - a.total);
}
async function relance(side, compte) {
  const r = await api(`/api/dossiers/${S.did}/relance-texte?side=${side}&compte=${encodeURIComponent(compte)}`);
  modal(`<h2>${side === "clients" ? "Relance client" : "Rappel de paiement fournisseur"} — ${esc(r.tiers)}</h2>
    <label>Texte (modifiable, montants calculés par le moteur)<textarea name="t" rows="12">${esc(r.texte)}</textarea></label>
    <div style="display:flex;gap:.5rem;flex-wrap:wrap"><button type="button" onclick="navigator.clipboard.writeText(this.form.t.value).then(()=>toast('Texte copié'))">${ic("copy")} Copier</button>
      <button type="button" onclick="location.href='mailto:?subject='+encodeURIComponent('${side === "clients" ? "Relance factures" : "Règlements à programmer"} ${esc(r.tiers).replace(/'/g, "")}')+'&body='+encodeURIComponent(this.form.t.value)">${ic("mail")} Ouvrir dans la messagerie</button></div>
    <div class="cols"><label>Canal utilisé<select name="canal"><option>Email</option><option>Téléphone</option><option>Courrier</option><option>Visite</option><option>Interne</option></select></label><label>Note<input name="note" placeholder="Ex. promesse de règlement le 30/11"></label></div>`,
    async (f) => {
      await api(`/api/entities/${S.eid}/relances`, { method: "POST", json: { side, compte, lignes: r.lignes, canal: f.get("canal"), note: f.get("note") } });
      S.ech[side] = null; await loadGlobals(true); toast("Relance enregistrée dans le suivi"); route();
    }, "Enregistrer la relance");
}

// ------------------------------- banque & brouillard ---------------------------
function bankDialog() {
  const accs = Object.keys(S.data.resultat.comptes_banque || {});
  modal(`<h2>Importer un relevé bancaire</h2><p class="small muted">CSV, XLSX ou PDF tabulaire. Astuce : déposez-le dans le dossier comtpa avec « Relevé ${esc(S.data.entite.code)} » dans le nom, il sera importé automatiquement.</p>
    <label>Compte de banque du Grand Livre<select name="acc">${accs.map((a) => `<option ${a === S.data.resultat.compte_banque_rapproche ? "selected" : ""}>${a}</option>`).join("")}</select></label>
    <label>Relevé<input type="file" name="file" required accept=".csv,.xlsx,.xls,.pdf,.txt"></label>`,
    async (f) => {
      const fd = new FormData(); fd.append("entity_id", S.eid); fd.append("bank_account", f.get("acc")); fd.append("file", f.get("file"));
      const r = await api("/api/import/bank", { method: "POST", body: fd });
      toast(r.doublon ? r.message : `${r.operations} opérations importées, rapprochement effectué`); S.data = null; route();
    }, "Importer et rapprocher");
}
async function secBanque(el, D) {
  const R = D.resultat, rec = R.rapprochement;
  if (!rec) {
    el.innerHTML = `<div class="glass empty"><h2>Aucun relevé bancaire</h2><p>Importez le relevé du compte ${esc(R.compte_banque_rapproche || "514x")} pour rapprocher ses opérations et générer le brouillard des frais, agios et encaissements non saisis. Solde Grand Livre des comptes 514x : <b>${dh(R.kpis.solde_banque_gl)}</b>.</p>
      ${canC() ? `<button class="primary" onclick="bankDialog()">${ic("upload")} Importer un relevé</button>` : ""}</div>`;
    return;
  }
  const s = rec.summary, nv = D.brouillard.filter((d) => d.statut === "Validé").length;
  el.innerHTML = `<div class="tiles">${tile("Solde relevé", cnt(s.solde_releve), "au " + dfr(s.date_arrete))}${tile("Solde Grand Livre", cnt(s.solde_gl), esc(R.compte_banque_rapproche), "var(--violet)")}
    ${tile("Écart résiduel inexpliqué", `<b class="${Number(s.ecart_residuel_inexplique) ? "crit" : "ok"}">${dh(s.ecart_residuel_inexplique)}</b>`, "", Number(s.ecart_residuel_inexplique) ? "var(--coral)" : "var(--mint)")}
    ${tile("Taux de rapprochement", cnt(s.taux_rapprochement || 0, "pct"), `${s.nb_certain} certains · ${s.nb_probable} probables · ${s.nb_non_rapproche} non rapprochés`, "var(--cyan)")}</div>
  <div class="cols"><div class="glass panel"><header><h2>État de rapprochement</h2><div class="sp"></div>${canC() ? `<button class="small" onclick="bankDialog()">${ic("upload")} Autre relevé</button>` : ""}</header><table><tbody>
    <tr><td>Solde du relevé</td><td class="n">${money(s.solde_releve)}</td></tr><tr><td>− Opérations du relevé non comptabilisées</td><td class="n">${money(s.operations_banque_non_comptabilisees)}</td></tr>
    <tr><td>Solde du Grand Livre</td><td class="n">${money(s.solde_gl)}</td></tr><tr><td>− Écritures du Grand Livre absentes du relevé</td><td class="n">${money(s.ecritures_gl_absentes_du_releve)}</td></tr>
    <tr><td><b>Écart résiduel</b></td><td class="n"><b>${money(s.ecart_residuel_inexplique)}</b></td></tr></tbody></table></div>
  <div class="glass panel"><header><h2>Relevé (${rec.bank_rows.length})</h2></header><div class="tablewrap" style="max-height:300px"><table><thead><tr><th>Date</th><th>Libellé</th><th class="n">Montant</th><th>Statut</th></tr></thead><tbody>
    ${rec.bank_rows.map((b) => `<tr><td>${dfr(b.date_operation)}</td><td>${esc(b.libelle)}</td><td class="n">${money(b.montant)}</td><td>${stPill(b.statut)}</td></tr>`).join("")}</tbody></table></div></div></div>
  <div class="glass panel"><header><h2>Brouillard de pré-comptabilisation</h2><div class="sp"></div><button class="small" onclick="dl(this,'/api/dossiers/${S.did}/brouillard.csv')">${ic("doc")} Exporter les ${nv} écriture(s) validée(s) pour Sage</button></header>
    <p class="note">Aucune écriture n'est passée dans Sage : seules les lignes validées par le vérificateur sont exportées.</p>
    ${D.brouillard.length ? `<div class="tablewrap"><table><thead><tr><th>Date</th><th>Libellé</th><th>Compte</th><th class="n">Débit</th><th class="n">Crédit</th><th class="n">Confiance</th><th>Justification</th><th>Statut</th><th></th></tr></thead><tbody>
    ${D.brouillard.map((d) => d.lignes.map((l, i) => `<tr>${i === 0 ? `<td rowspan="${d.lignes.length}">${dfr(d.date)}<div class="small dim">${esc(d.journal)}</div></td><td rowspan="${d.lignes.length}">${esc(d.libelle)}</td>` : ""}
      <td>${esc(l.compte)}</td><td class="n">${Number(l.debit) ? money(l.debit) : ""}</td><td class="n">${Number(l.credit) ? money(l.credit) : ""}</td>
      ${i === 0 ? `<td rowspan="${d.lignes.length}" class="n">${Math.round(d.confiance * 100)} %</td><td rowspan="${d.lignes.length}" class="small">${esc(d.justification)}${d.lettrage_propose ? `<br>${esc(d.lettrage_propose)}` : ""}${d.commentaire ? `<br><i>${esc(d.commentaire)}</i>` : ""}</td><td rowspan="${d.lignes.length}">${stPill(d.statut)}</td><td rowspan="${d.lignes.length}" style="white-space:nowrap">${draftActions(d)}</td>` : ""}</tr>`).join("")).join("")}</tbody></table></div>` : `<p class="muted">Toutes les opérations du relevé sont comptabilisées.</p>`}</div>
  <div class="glass panel"><header><h2>Grand Livre non rapproché (${rec.gl_unmatched.length})</h2></header><div class="tablewrap" style="max-height:300px"><table><thead><tr><th>Date</th><th>Pièce</th><th>Libellé</th><th class="n">Montant</th></tr></thead><tbody>
    ${rec.gl_unmatched.map((g) => `<tr><td>${dfr(g.date)}</td><td>${esc(g.journal)} ${esc(g.piece)}</td><td>${esc(g.libelle)}</td><td class="n">${money(g.montant)}</td></tr>`).join("")}</tbody></table></div></div>`;
  anomalyBlock(el, D, (a) => pageOf(a) === "releves", false);
}
function draftActions(d) {
  if (canC()) return d.statut === "Validé" ? "" : `<button class="small" onclick="editDraft(${d.id})">Modifier</button> ${d.statut !== "Prêt pour revue" ? `<button class="small good" onclick="draftSt(${d.id},'Prêt pour revue')">Prêt pour revue</button>` : ""}`;
  return `<button class="small good" onclick="draftSt(${d.id},'Validé')">Valider</button> <button class="small bad" onclick="draftSt(${d.id},'Rejeté')">Rejeter</button>`;
}
async function draftSt(id, st) { try { await api(`/api/drafts/${id}`, { method: "PATCH", json: { statut: st } }); S.data.brouillard.find((d) => d.id === id).statut = st; toast("Écriture : " + st); route(); } catch (e) { toast(e.message, true); } }
function editDraft(id) {
  const d = S.data.brouillard.find((x) => x.id === id);
  modal(`<h2>Modifier l'écriture proposée</h2><label>Libellé<input name="lib" value="${esc(d.libelle)}" maxlength="69"></label>
    ${d.lignes.map((l, i) => `<div class="cols" style="grid-template-columns:2fr 1fr 1fr"><label>Compte<input name="c${i}" value="${esc(l.compte)}" pattern="\\d{4,12}" required></label><label>Débit<input name="d${i}" value="${l.debit}"></label><label>Crédit<input name="k${i}" value="${l.credit}"></label></div>`).join("")}
    <p class="small muted">L'écriture doit rester équilibrée ; la modification est tracée.</p>`,
    async (f) => { const lignes = d.lignes.map((_, i) => ({ compte: f.get("c" + i), debit: (f.get("d" + i) || "0").replace(",", "."), credit: (f.get("k" + i) || "0").replace(",", ".") }));
      await api(`/api/drafts/${id}`, { method: "PUT", json: { lignes, libelle: f.get("lib") } }); S.data = null; toast("Écriture modifiée"); route(); });
}

// ------------------------------- situation provisoire -----------------------
async function secSituation(el, D) {
  const R = D.resultat, c = R.cpc, t = R.tresorerie, useEst = S.withEst;
  const res = useEst || !c.resultats_gl_seul ? c.resultats : c.resultats_gl_seul;
  const val = (r) => (useEst ? r.total : r.grand_livre);
  el.innerHTML = `<div class="filters"><div class="seg"><button class="${!useEst ? "on" : ""}" onclick="S.withEst=false;route()">Grand Livre seul</button><button class="${useEst ? "on" : ""}" onclick="S.withEst=true;route()">Grand Livre + estimations</button></div>
    <span class="pill ${R.completude.score >= 80 ? "p-ok" : R.completude.score >= 50 ? "p-warn" : "p-crit"}">Situation ${esc(R.completude.badge.toLowerCase())} — complétude ${R.completude.score} %</span></div>
  <div class="tiles">${tile("Résultat d'exploitation", cnt(res.resultat_exploitation), "", "var(--cyan)")}${tile("Résultat financier", cnt(res.resultat_financier), "", "var(--blue)")}${tile("Résultat avant impôt", cnt(res.resultat_avant_impot), "", Number(res.resultat_avant_impot) < 0 ? "var(--coral)" : "var(--mint)")}${tile("Résultat net approximatif", cnt(res.resultat_net_approx), "après IS indicatif", "var(--violet)")}</div>
  <div class="cols"><div class="glass panel"><header><h2>CPC provisoire simplifié</h2><div class="sp"></div><span class="small muted">${dfr(c.periode.debut)} → ${dfr(c.periode.fin)}</span></header>
    <table><thead><tr><th>Rubrique (PCG Maroc)</th><th class="n">Grand Livre</th><th class="n">Estimations</th><th class="n">Retenu</th></tr></thead><tbody>
    ${c.rubriques.map((r) => `<tr><td><b>${esc(r.libelle)}</b></td><td class="n">${money(r.grand_livre)}</td><td class="n">${Number(r.estimation) ? money(r.estimation) : ""}</td><td class="n"><b>${money(val(r))}</b></td></tr>
      ${r.detail.map((d) => `<tr><td style="padding-left:1.4rem" class="muted">${esc(d.libelle)}</td><td class="n muted">${money(d.grand_livre)}</td><td class="n muted">${Number(d.estimation) ? money(d.estimation) : ""}</td><td class="n muted">${money(useEst ? d.total : d.grand_livre)}</td></tr>`).join("")}`).join("")}
    ${[["resultat_exploitation", "Résultat d'exploitation"], ["resultat_financier", "Résultat financier"], ["resultat_courant", "Résultat courant"], ["resultat_non_courant", "Résultat non courant"], ["resultat_avant_impot", "Résultat avant impôt"], ["is_indicatif", "IS indicatif (à valider)"], ["resultat_net_approx", "Résultat net approximatif"]]
      .map(([k, l]) => `<tr><td><b>${l}</b></td><td></td><td></td><td class="n"><b class="${Number(res[k]) < 0 ? "crit" : ""}">${money(res[k])}</b></td></tr>`).join("")}</tbody></table></div>
  <div><div class="glass panel"><header><h2>Trésorerie prévisionnelle</h2><div class="sp"></div><span class="src">${esc(t.source_solde)}</span></header>
    ${columns(t.horizons.map((h) => ({ label: h.horizon, value: Number(h.solde_projete) })), { color: "var(--cyan)", h: 150 })}
    <table><thead><tr><th>Horizon</th><th class="n">Encaissements</th><th class="n">Décaissements</th><th class="n">Estimations</th><th class="n">Solde projeté</th></tr></thead><tbody>
    ${t.horizons.map((h) => `<tr><td>${esc(h.horizon)}<div class="small dim">${dfr(h.date)}</div></td><td class="n">${money(h.encaissements_attendus)}</td><td class="n">${money(h.decaissements_prevus)}</td><td class="n">${money(h.estimations)}</td><td class="n"><b class="${Number(h.solde_projete) < 0 ? "crit" : ""}">${money(h.solde_projete)}</b></td></tr>`).join("")}</tbody></table>
    <p class="small muted">Départ ${dh(t.solde_depart)} au ${dfr(t.date_reference)} ; échus inclus dans le premier horizon (clients ${kdh(t.creances_echues)}, fournisseurs ${kdh(t.dettes_echues)}).</p></div>
  <div class="glass panel"><header><h2>Hypothèses provisoires (${D.estimations.length})</h2><div class="sp"></div>${canC() ? `<button class="small primary" onclick="estDialog()">Ajouter</button>` : ""}</header><p class="small muted">FNP, charges récurrentes non saisies, ajustements — jamais mêlés aux écritures du Grand Livre.</p>
    <table><thead><tr><th>Libellé</th><th>Compte</th><th class="n">Montant</th><th>Date</th><th>Statut</th><th></th></tr></thead><tbody>
    ${D.estimations.map((e) => `<tr><td>${esc(e.libelle)}<div class="small dim">${esc(e.type)} · ${esc(e.created_by)}</div></td><td>${esc(e.compte)}</td><td class="n">${money(e.montant)}</td><td>${dfr(e.date)}</td><td>${stPill(e.statut === "Active" ? "En cours" : e.statut)}</td><td>${canC() ? `<button class="small" onclick="estDialog(${e.id})">Modifier</button>` : ""}</td></tr>`).join("") || `<tr><td colspan="6" class="muted">Aucune estimation.</td></tr>`}</tbody></table></div></div></div>`;
}
function estDialog(id) {
  const e = id ? S.data.estimations.find((x) => x.id === id) : { type: "FNP / charge à payer", libelle: "", compte: "61", montant: "", date: S.data.dossier.end, expiration: "", statut: "Active" };
  modal(`<h2>${id ? "Modifier" : "Ajouter"} une estimation</h2>
    <label>Type<select name="type">${["FNP / charge à payer", "Charge récurrente non saisie", "Produit à recevoir", "Ajustement ponctuel"].map((t) => `<option ${t === e.type ? "selected" : ""}>${t}</option>`).join("")}</select></label>
    <label>Libellé<input name="libelle" required value="${esc(e.libelle)}" placeholder="Ex. Loyer novembre non facturé"></label>
    <div class="cols"><label>Compte PCG (6 ou 7)<input name="compte" required pattern="[67]\\d{2,11}" value="${esc(e.compte)}"></label><label>Montant HT (DH)<input name="montant" required inputmode="decimal" value="${esc(e.montant)}"></label></div>
    <div class="cols"><label>Date de rattachement<input type="date" name="date" required value="${esc(e.date)}"></label><label>Expiration<input type="date" name="expiration" value="${esc(e.expiration || "")}"></label></div>
    <label>Statut<select name="statut">${["Active", "Comptabilisée", "Annulée"].map((t) => `<option ${t === e.statut ? "selected" : ""}>${t}</option>`).join("")}</select></label>`,
    async (f) => { const b = Object.fromEntries(f.entries()); b.montant = String(b.montant).replace(/\s/g, "").replace(",", "."); if (!b.expiration) b.expiration = null;
      await api(id ? `/api/estimations/${id}` : `/api/entities/${S.eid}/estimations`, { method: id ? "PUT" : "POST", json: b });
      S.data = await api(`/api/dossiers/${S.did}/analyse`, { method: "POST" }); toast("Estimation enregistrée — situation recalculée"); route(); });
}

// ------------------------------- clôture / règles / audit -------------------
async function secCloture(el, D) {
  const opts = (s) => (canV() ? ["À faire", "En cours", "Terminé", "Visé"] : ["À faire", "En cours", "Terminé"]).map((o) => `<option ${o === s ? "selected" : ""}>${o}</option>`).join("");
  const comp = D.resultat.completude || {};
  el.innerHTML = `<div class="cols"><div class="glass panel"><header><h2>Checklist — ${esc(D.dossier.label)}</h2></header>
    <p class="note">Le visa final est réservé au vérificateur, et bloqué tant qu'une anomalie critique reste ouverte ou en attente de complément.</p>
    <div class="check">${D.checklist.map((s) => { const locked = s.step === D.checklist.length && !canV();
      return `<div class="st ${s.statut === "Visé" ? "vis" : s.statut === "Terminé" ? "done" : ""}"><span class="no">${s.step}</span><div><b>${esc(s.label)}</b><div class="small muted">${s.updated_by ? `${esc(s.updated_by)}, le ${dfr(s.updated_at)}` : "—"}${s.commentaire ? ` — ${esc(s.commentaire)}` : ""}</div></div>
      ${locked ? stPill(s.statut) : `<select data-step="${s.step}" aria-label="Statut">${opts(s.statut)}</select>`}</div>`; }).join("")}</div></div>
    <div class="glass panel"><header><h2>Indice de complétude</h2></header><div style="display:grid;place-items:center;margin:.5rem 0 1rem">${gauge(comp.score || 0, "xl", esc(comp.badge || ""))}</div>
      <table><thead><tr><th>Composante</th><th class="n">Poids</th><th class="n">Score</th></tr></thead><tbody>
      ${Object.entries(comp.composantes || {}).map(([c, v]) => `<tr><td>${{ rapprochement: "Rapprochement bancaire", fraicheur: "Fraîcheur de l'extraction", lettrage: "Lettrage des comptes tiers", estimations: "Faible poids des estimations" }[c] || c}</td><td class="n">${comp.poids[c]}</td><td class="n">${v} %</td></tr>`).join("")}</tbody></table>
      ${(comp.notes || []).map((n) => `<p class="note">${esc(n)}</p>`).join("")}
      <p class="small muted">Sources : GL ${esc(D.resultat.imports?.gl?.filename)} (SHA-256 ${esc((D.resultat.imports?.gl?.sha256 || "").slice(0, 12))}…) · relevé ${esc(D.resultat.imports?.banque?.filename || "aucun")}</p></div></div>`;
  $$("select[data-step]", el).forEach((sel) => (sel.onchange = async () => {
    try { await api(`/api/dossiers/${S.did}/checklist/${sel.dataset.step}`, { method: "PATCH", json: { statut: sel.value, texte: null } }); S.data = null; toast("Étape mise à jour"); route(); }
    catch (e) { toast(e.message, true); route(); }
  }));
}
async function secRegles(el, D) {
  const list = await api(`/api/rules?entity_id=${S.eid}`);
  el.innerHTML = `<div class="glass panel"><header><h2>Règles récurrentes</h2><div class="sp"></div>${canC() ? `<button class="small primary" onclick="ruleDialog()">Ajouter une règle</button>` : ""}</header>
  <p class="note">Une règle de justification classe automatiquement « Justifié » les anomalies du même code dont le libellé ou le compte correspond au motif. Une règle de brouillard propose un compte pour un libellé bancaire. Le vérificateur garde la validation finale.</p>
  <div class="tablewrap"><table><thead><tr><th>Type</th><th>Portée</th><th>Code</th><th>Motif</th><th>Justification / compte</th><th>Créée par</th><th>État</th></tr></thead><tbody>
  ${list.map((r) => `<tr><td>${esc(r.type)}</td><td>${r.entity_id ? "Cette société" : "Toutes"}</td><td>${esc(r.code || "Tous")}</td><td><code>${esc(r.motif)}</code></td><td>${esc(r.justification || "")} ${esc(r.compte || "")} ${esc(r.libelle || "")}</td><td>${esc(r.created_by)}<div class="small dim">${dfr(r.created)}</div></td>
    <td><button class="small ${r.actif ? "good" : ""}" onclick="toggleRule(${r.id},${r.actif ? 0 : 1})">${r.actif ? "Active" : "Inactive"}</button></td></tr>`).join("") || `<tr><td colspan="7" class="muted">Aucune règle. Créez-en depuis « Justifier » sur une anomalie.</td></tr>`}</tbody></table></div></div>`;
}
function ruleDialog() {
  const codes = [...new Set(S.data.anomalies.map((a) => a.code))].sort();
  modal(`<h2>Nouvelle règle récurrente</h2><label>Type<select name="type"><option value="justification">Justification d'anomalie</option><option value="brouillard">Proposition de brouillard bancaire</option></select></label>
    <label>Code anomalie<select name="code"><option value="">Tous</option>${codes.map((c) => `<option>${c}</option>`).join("")}</select></label>
    <label>Motif (texte ou expression régulière)<input name="motif" required placeholder="Ex. VROOM VROOM ou FRAIS SMS"></label><label>Justification<input name="justification" placeholder="Ex. Location intra-groupe exonérée"></label>
    <div class="cols"><label>Compte (brouillard)<input name="compte" pattern="\\d{4,12}"></label><label>Libellé (brouillard)<input name="libelle"></label></div>`,
    async (f) => { const b = Object.fromEntries(f.entries()); b.entity_id = S.eid; if (!b.code) b.code = null; await api("/api/rules", { method: "POST", json: b }); toast("Règle créée — relancez l'analyse pour l'appliquer"); route(); });
}
async function toggleRule(id, on) { await api(`/api/rules/${id}`, { method: "PATCH", json: { statut: on ? "actif" : "inactif" } }); route(); }
async function secAudit(el) {
  const r = await api(`/api/audit?entity_id=${S.eid}&limit=500`);
  el.innerHTML = `<div class="glass panel"><header><h2>Journal d'audit</h2><div class="sp"></div>${r.integrite.ok ? `<span class="pill p-ok">Chaîne intègre · ${r.integrite.verifiees} traces</span>` : `<span class="pill p-crit">Chaîne rompue à la trace ${r.integrite.rompue_a}</span>`}</header>
  <p class="note">Chaque trace est chaînée à la précédente par empreinte SHA-256 ; la base interdit toute modification ou suppression.</p>
  <div class="tablewrap"><table><thead><tr><th>Horodatage</th><th>Utilisateur</th><th>Action</th><th>Objet</th><th>Avant</th><th>Après</th></tr></thead><tbody>
  ${r.rows.map((a) => `<tr><td>${dfr(a.ts)} ${a.ts.slice(11, 19)}</td><td>${esc(a.username || "système")}<div class="small dim">${esc(a.role || "")}</div></td><td>${esc(a.action)}</td><td>${esc(a.object_type)} ${esc(a.object_id)}</td><td class="small">${esc((a.before_json || "").slice(0, 160))}</td><td class="small">${esc((a.after_json || "").slice(0, 220))}</td></tr>`).join("")}</tbody></table></div></div>`;
}


// =============================== aide & sous-pages =============================
const HELP = {
  dashboard: ["Une vue d'une minute sur la société : chiffre d'affaires, résultat, trésorerie et nombre de points ouverts par thème.", "Chaque tuile est cliquable et ouvre la page du contrôle concerné. La jauge mesure la fiabilité de la situation (rapprochement, lettrage, fraîcheur).", "Commencez toujours par « À faire » : la liste y est triée par priorité."],
  afaire: ["La liste de travail : tous les points ouverts, regroupés par thème et triés par gravité.", "Pour chaque point : ce qui ne va pas, pourquoi c'est important, et quoi faire. « Ouvrir » mène à la page détaillée.", "Traitez d'abord les points « Élevée » ; justifiez ou corrigez, le vérificateur valide ensuite."],
  guide: ["Le mode d'emploi de la plateforme et la liste de tous les contrôles effectués.", "Suivez les étapes dans l'ordre. Le catalogue explique chaque contrôle en langage simple.", "En cas de doute sur un point, lisez sa rubrique « Pourquoi » dans le catalogue."],
  "tva-factures": ["Vérifie, facture par facture, que la TVA est cohérente avec le hors taxe, le bon compte et le bon sens (PCG Maroc).", "Les tuiles comptent les anomalies par type ; cliquez une ligne du tableau pour voir les écritures du Grand Livre.", "Une exonération légitime se justifie une fois et se mémorise en règle récurrente."],
  "tva-declaration": ["Reconstitue la déclaration de chaque mois au régime de l'encaissement : TVA sur les factures clients encaissées moins TVA sur les factures fournisseurs payées, moins le crédit reporté.", "Comparez la colonne « Recalculé » à « Comptabilisé » (OD de TVA) puis à « Déclaré » (à saisir depuis la déclaration déposée sur SIMPL).", "Saisissez chaque mois le montant déposé : l'écart devient exact et tracé."],
  "tva-verifiee": ["Croise trois sources pour chaque période déclarée : le Grand Livre, le fichier de vérification préparé par l'équipe (relevés des déductions et des encaissements) et la déclaration déposée par EDI sur SIMPL.", "Chaque ligne de l'équipe est contrôlée (paiement dans la période, délai d'un an, espèces, doublon, ICE, calcul, écriture au GL) puis la TVA est recalculée : relevé de l'équipe − lignes rejetées + oublis du GL. La colonne « Régularisation » est l'écart avec la déclaration déposée (à défaut, celle préparée par l'équipe).", "Injectez les fichiers de l'équipe puis les déclarations EDI (XML du relevé des déductions, PDF de la déclaration ou récapitulatif Excel). Les fichiers déposés dans le dossier TVA sont pris automatiquement."],
  "tva-import": ["Contrôle les dossiers d'importation : la TVA payée en douane (DUM) doit être isolée sur 34552800 et présente sur chaque import.", "Une ligne = un dossier (journal + date). TVA douane et TVA des frais d'approche sont séparées.", "Rapprochez chaque dossier de la quittance ADII et de la facture du transitaire."],
  delais: ["Applique la loi 69-21 : délai de 60 jours (ou convenu, plafonné à 120), amende due au Trésor par le débiteur en retard.", "Basculez Fournisseurs / Clients. Cliquez une facture pour voir ses règlements et le calcul de l'amende.", "Préparez l'état trimestriel depuis cette page avant la date de dépôt."],
  "ech-clients": ["Les factures clients non encaissées, par ancienneté, avec les relances à faire.", "La barre colorée montre la répartition par tranche de retard ; le tableau liste les tiers.", "Relancez dès 7 jours de retard ; documentez les litiges."],
  "ech-fournisseurs": ["Les factures fournisseurs à payer, par échéance, avec l'amende Loi 69-21 qui court.", "Le montant « à payer sous 7 j » sert à préparer la trésorerie de la semaine.", "Payez en priorité les factures proches de l'échéance légale."],
  effets: ["Suit les effets de commerce (LCN) : remis au fournisseur à une date, débités par la banque plus tard. Pour la loi 69-21, c'est la date de débit qui compte.", "« En circulation » = effet remis mais pas encore débité ; « Dénoué » = débité sur le relevé.", "Un effet en circulation depuis plus de 120 jours est à vérifier sur le relevé."],
  "banque-mensuel": ["Rapproche chaque compte bancaire mois par mois : mouvements et solde de fin de mois de la comptabilité contre le relevé.", "Vert = rapproché, rouge = écart, orange = relevé manquant. Cliquez un compte pour voir les montants.", "Un rapprochement par mois et par compte, sans attendre la clôture."],
  releves: ["Pointe ligne à ligne le dernier relevé importé avec le Grand Livre et propose les écritures manquantes (frais, agios, encaissements).", "L'état de rapprochement explique l'écart ; le brouillard liste les écritures proposées.", "Rien n'est passé dans Sage : seules les écritures validées sont exportées."],
  caisse: ["Vérifie qu'aucune caisse ne passe en négatif, que les découverts bancaires sont autorisés et que la TVA sur commissions bancaires (10 %) est comptabilisée.", "Trois tableaux : banques, caisses, commissions par mois.", "Une caisse créditrice est un motif classique de rejet de comptabilité : à corriger en priorité."],
  qualite: ["Contrôle la fiabilité du Grand Livre : numérotation continue des factures de vente, compte habituel de chaque tiers, pièces déséquilibrées, doublons, décimales.", "Les séries de numérotation montrent les numéros manquants ; les comptes habituels montrent les imputations atypiques.", "Une facture manquante dans la série doit être retrouvée ou annulée par avoir."],
  paie: ["Vérifie que les charges sociales (CNSS, AMO) sont payées avant le 10 du mois suivant et l'IR retenu avant la fin du mois suivant.", "Une ligne par mois et par organisme : montant dû, échéance, date de paiement, statut.", "Programmez les virements CNSS et IR dès la paie validée."],
  situation: ["Le compte de produits et charges provisoire et la trésorerie projetée, avec ou sans vos estimations (FNP, charges non saisies).", "Basculez « Grand Livre seul » / « + estimations » pour mesurer l'impact des hypothèses.", "Une estimation est datée et expire : elle ne remplace pas la saisie."],
  cloture: ["La checklist de clôture de la période, étape par étape, jusqu'au visa du vérificateur.", "Chaque étape est horodatée ; le visa est bloqué tant qu'un point critique reste ouvert.", "Avancez la checklist au fil de l'eau plutôt qu'en fin de mois."],
  regles: ["Les règles récurrentes : justifications automatiques et comptes proposés pour le brouillard bancaire.", "Une règle s'applique au code d'anomalie et au motif (texte) indiqués.", "Créez une règle seulement pour un cas réellement récurrent et documenté."],
  audit: ["La trace inaltérable de toutes les actions (imports, justifications, validations).", "Chaque ligne est chaînée par empreinte : la mention « Chaîne intègre » prouve l'absence de modification.", "Consultez-la en cas de question sur qui a validé quoi."],
};
function helpBox(key) {
  const h = HELP[key]; if (!h) return "";
  const open = localStorage.getItem("help_" + key) !== "0";
  return `<details class="help glass" ${open ? "open" : ""} ontoggle="localStorage.setItem('help_${key}', this.open ? '1' : '0')"><summary>${ic("help")} Comment utiliser cette page</summary>
    <div class="hgrid"><div><b>À quoi elle sert</b><p>${h[0]}</p></div><div><b>Comment la lire</b><p>${h[1]}</p></div><div><b>Bonne pratique</b><p>${h[2]}</p></div></div></details>`;
}
const isOpenA = (a) => a.statut === "Ouvert" || a.statut === "Complément demandé";
const pageOf = (a) => a.page || "qualite";
const CRIT_ORDER = { "Élevée": 0, "Moyenne": 1, "Faible": 2 };
const PAGE_LABEL = () => Object.fromEntries(SECTIONS.flatMap(([, it]) => it.map(([k, l]) => [k, l])));

async function secAFaire(el, D) {
  const open = D.anomalies.filter(isOpenA);
  const groups = {}; open.forEach((a) => (groups[pageOf(a)] = groups[pageOf(a)] || []).push(a));
  const labels = PAGE_LABEL(), order = SECTIONS.flatMap(([, it]) => it.map(([k]) => k));
  const nbE = open.filter((a) => a.criticite === "Élevée").length;
  const next = D.checklist.find((s) => !["Terminé", "Visé"].includes(s.statut));
  el.innerHTML = `<div class="tiles">${tile("Points ouverts", cnt(open.length, "int"), "à justifier ou corriger", "var(--coral)")}${tile("Priorité élevée", cnt(nbE, "int"), "à traiter en premier", "var(--coral)")}
    ${tile("En attente du vérificateur", cnt(D.anomalies.filter((a) => a.statut === "Justifié par comptable").length, "int"), "justifiés, à valider", "var(--blue)")}
    ${tile("Prochaine étape de clôture", `<b style="font-size:1rem">${esc(next ? next.label : "Clôture terminée")}</b>`, next ? `étape ${next.step}/${D.checklist.length}` : "", "var(--mint)", `#/s/${S.eid}/cloture`)}</div>
  ${Object.keys(groups).length ? Object.entries(groups).sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0])).map(([pg, list]) => {
    list.sort((a, b) => CRIT_ORDER[a.criticite] - CRIT_ORDER[b.criticite]);
    const byCode = {}; list.forEach((a) => (byCode[a.code] = byCode[a.code] || []).push(a));
    return `<div class="glass panel todo"><header><h2>${esc(labels[pg] || pg)}</h2><span class="pill p-crit">${list.length}</span><div class="sp"></div><button class="small primary" onclick="S.f={crit:'',st:'',q:'',cat:''};nav('#/s/${S.eid}/${pg}')">Ouvrir la page</button></header>
      ${Object.values(byCode).map((as) => { const a = as[0]; return `<div class="todo-it">${critPill(a.criticite)}<div><b>${esc(a.titre || a.code)}</b> <span class="muted small">× ${as.length}</span>
        <p class="small">${msg(a.message)}${as.length > 1 ? ` <span class="dim">(et ${as.length - 1} autre(s))</span>` : ""}</p>
        <p class="small why"><b>Pourquoi :</b> ${esc(a.pourquoi)}</p><p class="small fix"><b>Que faire :</b> ${esc(a.que_faire)}</p></div></div>`; }).join("")}</div>`;
  }).join("") : `<div class="glass empty"><h2>Rien à traiter</h2><p>Aucun point ouvert sur cette période. Passez à la <a href="#/s/${S.eid}/cloture">checklist de clôture</a>.</p></div>`}`;
}

async function secGuide(el, D) {
  if (!S.cat) S.cat = await api("/api/catalogue");
  const byPage = {}; Object.entries(S.cat.controles).forEach(([k, v]) => (byPage[v.page] = byPage[v.page] || []).push([k, v]));
  const labels = PAGE_LABEL();
  const steps = [["Déposer les fichiers", "Placez le Grand Livre Sage (export xlsx) et les relevés bancaires de chaque société dans le dossier « comtpa ». La plateforme les importe automatiquement (bouton ↻ en haut)."],
    ["Lire le tableau de bord", "Chaque société a sa carte sur l'accueil ; ouvrez-la et lisez les tuiles : elles indiquent où sont les problèmes."],
    ["Traiter la liste « À faire »", "Elle regroupe tous les points ouverts, triés par gravité, avec l'explication et l'action à mener."],
    ["Justifier ou corriger", "Le comptable corrige dans Sage puis relance l'analyse, ou justifie le point (mémorisable en règle récurrente)."],
    ["Saisir la déclaration de TVA déposée", "Dans TVA › Déclaration mensuelle, saisissez les montants déposés : la plateforme compare au recalcul."],
    ["Valider et viser", "Le vérificateur valide, rejette ou demande un complément ; il vise la checklist de clôture quand plus aucun point critique n'est ouvert."]];
  el.innerHTML = `<div class="cols"><div class="glass panel"><header><h2>Le cycle mensuel en 6 étapes</h2></header><ol class="steps">${steps.map(([t, d]) => `<li><b>${t}</b><p class="small">${d}</p></li>`).join("")}</ol></div>
    <div class="glass panel"><header><h2>Qui fait quoi</h2></header><table><tbody>
      <tr><td><b>Comptable</b></td><td class="small">Importe, corrige, justifie, saisit les déclarations, propose le brouillard bancaire, avance la checklist.</td></tr>
      <tr><td><b>Vérificateur</b></td><td class="small">Valide ou rejette les justifications, valide le brouillard, vise la clôture.</td></tr>
      <tr><td><b>Administrateur</b></td><td class="small">Crée les comptes et réinitialise les mots de passe.</td></tr></tbody></table>
      <h3 style="margin-top:1rem">Les statuts d'un point</h3><p class="small">${stPill("Ouvert")} à traiter · ${stPill("Justifié par comptable")} en attente du vérificateur · ${stPill("Complément demandé")} retour au comptable · ${stPill("Validé")} clos · ${stPill("Rejeté")} justification refusée</p>
      <h3 style="margin-top:1rem">Les niveaux de gravité</h3><p class="small">${critPill("Élevée")} risque fiscal ou financier direct · ${critPill("Moyenne")} à corriger avant clôture · ${critPill("Faible")} amélioration de la qualité</p></div></div>
  <div class="glass panel"><header><h2>Catalogue des contrôles (${Object.keys(S.cat.controles).length})</h2><div class="sp"></div><label class="small">Rechercher <input id="gq" placeholder="TVA, caisse, LCN…"></label></header>
    <div id="gcat">${Object.entries(byPage).map(([pg, items]) => `<div class="catgrp"><h3><a href="#/s/${S.eid}/${pg}">${esc(labels[pg] || S.cat.pages[pg] || pg)}</a></h3>${items.map(([k, v]) => `<details class="catit" data-s="${esc((v.titre + " " + v.pourquoi + " " + k).toLowerCase())}"><summary><b>${esc(v.titre)}</b> <span class="dim small">${k}</span></summary><p class="small"><b>Pourquoi :</b> ${esc(v.pourquoi)}</p><p class="small"><b>Que faire :</b> ${esc(v.que_faire)}</p></details>`).join("")}</div>`).join("")}</div></div>`;
  $("#gq").oninput = (e) => { const q = e.target.value.toLowerCase(); $$(".catit", el).forEach((d) => (d.style.display = !q || d.dataset.s.includes(q) ? "" : "none")); };
}

async function secTvaDecl(el, D) {
  const T = D.resultat.declaration_tva || { mois: [] }, edit = canC() || canV();
  const z = (v) => (v === null || v === undefined ? "" : money(v));
  const gapCls = (v) => (v === null || v === undefined ? "" : Math.abs(Number(v)) > 50 ? "crit" : "ok");
  const totDue = T.mois.reduce((a, m) => a + Number(m.tva_due_theorique), 0);
  el.innerHTML = `<div class="tiles">${tile("TVA due recalculée (période)", cnt(totDue), "régime de l'encaissement", "var(--cyan)")}
    ${tile("Mois saisis", cnt(T.mois.filter((m) => m.tva_due_declaree !== null && m.tva_due_declaree !== undefined || m.credit_declare).length, "int"), `sur ${T.mois.length}`, "var(--blue)")}
    ${tile("Écarts avec la déclaration", cnt(D.anomalies.filter((a) => a.code === "TVA_DECL_ECART_DECLARE").length, "int"), "au-delà de 50 DH", "var(--coral)")}
    ${tile("Écarts avec l'OD de TVA", cnt(D.anomalies.filter((a) => a.code === "TVA_DECL_ECART_COMPTA").length, "int"), "estimation", "var(--saff)")}</div>
  ${Object.keys(T.estime_taux_defaut || {}).length ? `<p class="note">Factures reprises en à-nouveau (sans détail de TVA) : TVA estimée au taux de ${T.taux_defaut_reports_pct} %. Le recalcul de ces mois est indicatif.</p>` : ""}
  <div class="glass panel"><header><h2>Déclaration mensuelle reconstituée</h2><div class="sp"></div>${edit ? `<button class="small primary" id="dsave">Enregistrer les montants déclarés</button>` : ""}</header>
  <div class="tablewrap"><table class="decl"><thead><tr><th rowspan="2">Mois</th><th colspan="5" class="grp-h">Recalculé à partir des encaissements et paiements</th><th colspan="2" class="grp-h">Comptabilisé (OD)</th><th colspan="2" class="grp-h">Déclaré (SIMPL)</th><th colspan="2" class="grp-h">Écarts</th></tr>
    <tr><th class="n">TVA exigible</th><th class="n">TVA déductible</th><th class="n">Crédit reporté</th><th class="n">TVA due</th><th class="n">Crédit</th><th class="n">TVA due</th><th class="n">Crédit</th><th class="n">TVA due</th><th class="n">Crédit</th><th class="n">vs OD</th><th class="n">vs déclaré</th></tr></thead><tbody>
    ${T.mois.map((m) => `<tr><td>${esc(m.libelle)}</td><td class="n">${money(m.tva_exigible)}</td><td class="n">${money(m.tva_deductible)}${Number(m.dont_import) ? `<div class="small dim">dont import ${money(m.dont_import)}</div>` : ""}</td><td class="n">${money(m.credit_reporte)}</td>
      <td class="n"><b>${money(m.tva_due_theorique)}</b></td><td class="n">${money(m.credit_theorique)}</td><td class="n">${money(m.tva_due_comptabilisee)}</td><td class="n">${money(m.credit_comptabilise)}</td>
      <td class="n">${edit ? `<input class="numin" data-m="${m.mois}" data-k="tva_due" value="${z(m.tva_due_declaree)}" inputmode="decimal" aria-label="TVA due déclarée ${m.libelle}">` : z(m.tva_due_declaree)}</td>
      <td class="n">${edit ? `<input class="numin" data-m="${m.mois}" data-k="credit" value="${z(m.credit_declare)}" inputmode="decimal" aria-label="Crédit déclaré ${m.libelle}">` : z(m.credit_declare)}</td>
      <td class="n ${m.ecart_comptabilise !== null && Math.abs(Number(m.ecart_comptabilise)) > 50 ? "warn" : ""}">${z(m.ecart_comptabilise)}</td><td class="n ${gapCls(m.ecart_declare)}">${z(m.ecart_declare)}</td></tr>`).join("")}</tbody></table></div>
  <p class="small muted">Formule : TVA due = TVA des factures clients encaissées dans le mois − TVA des factures fournisseurs payées dans le mois (y compris TVA de douane) − crédit du mois précédent. Un écart positif signifie que la déclaration ou l'OD est inférieure au recalcul.</p></div>`;
  if (edit) $("#dsave").onclick = async (ev) => {
    const by = {}; $$(".numin", el).forEach((i) => { (by[i.dataset.m] = by[i.dataset.m] || { mois: i.dataset.m })[i.dataset.k] = i.value.replace(/\s/g, ""); });
    ev.target.disabled = true;
    try { await api(`/api/entities/${S.eid}/tva-declarations`, { method: "PUT", json: Object.values(by) }); S.data = null; toast("Déclarations enregistrées — analyse relancée"); route(); }
    catch (e) { toast(e.message, true); ev.target.disabled = false; }
  };
  anomalyBlock(el, D, (a) => pageOf(a) === "tva-declaration", false);
}

const VST = { "Conforme": "p-ok", "À revoir": "p-warn", "À régulariser": "p-crit" };
const LST = { "Retenue": "p-ok", "À justifier": "p-warn", "Rejetée": "p-crit" };
function tvaDialog(kind) {
  const edi = kind === "tva_edi";
  modal(`<h2>${edi ? "Injecter une déclaration EDI" : "Injecter une vérification de l'équipe"}</h2>
    <p class="small muted">${edi ? "XML du relevé des déductions (SIMPL), PDF de la déclaration déposée, ou récapitulatif Excel (une ligne par période : TVA exigible, déductible, crédit antérieur, TVA due, crédit)." : "Classeur « TVA " + esc(S.data.entite.code) + " MM-AA VF.xlsx » avec les onglets DEC (déductions) et ENC (encaissements). La période est lue sur les dates de paiement ; la version VF remplace les V1/V2."}</p>
    <label>Fichier<input type="file" name="file" required accept="${edi ? ".xml,.pdf,.xlsx,.xls,.csv" : ".xlsx,.xls,.xlsm"}" multiple></label>`,
    async (f) => {
      const files = f.getAll("file"); let n = 0, msgs = [];
      for (const file of files) {
        const fd = new FormData(); fd.append("kind", kind); fd.append("entity_id", S.eid); fd.append("file", file);
        const r = await api("/api/import/tva", { method: "POST", body: fd });
        if (!r.doublon) n++;
        if (r.ignores?.length) msgs.push(...r.ignores);
      }
      toast(`${n} fichier(s) injecté(s)${msgs.length ? " — " + msgs.join(" ; ") : ""}`); S.data = null; route();
    }, "Injecter et analyser");
}
async function secTvaVerif(el, D) {
  const T = D.resultat.tva_verifiee || { periodes: [], lignes: [], oublis: [] }, edit = canC();
  const P = T.periodes || [], sy = T.synthese || {};
  if (S.tvap && !P.find((p) => p.periode === S.tvap)) S.tvap = null;
  const cur = P.find((p) => p.periode === S.tvap) || P.find((p) => p.statut !== "Conforme") || P[0];
  const f = S.tvaf || "pb";
  const inj = edit ? `<button class="small primary" onclick="tvaDialog('tva_equipe')">${ic("upload")} Injecter la vérification de l'équipe</button>
    <button class="small" onclick="tvaDialog('tva_edi')">${ic("upload")} Injecter une déclaration EDI</button>` : "";
  if (!P.length) {
    el.innerHTML = `<div class="glass empty"><h2>Aucune vérification de l'équipe</h2><p>Injectez les classeurs TVA de l'équipe (ou déposez-les dans le dossier TVA de comtpa) : chaque ligne sera contrôlée et croisée avec le Grand Livre, puis avec les déclarations EDI.</p><div class="act">${inj}</div></div>`;
    return;
  }
  const reg = Number(sy.regularisation_totale || 0);
  const lines = T.lignes.filter((l) => l.periode === cur.periode && (f === "all" || (f === "pb" ? l.statut !== "Retenue" : l.statut === f)));
  const oub = T.oublis.filter((o) => o.periode === cur.periode);
  const ref = (p) => p.reference.source === "EDI" ? "EDI" : "équipe";
  const res = (r) => Number(r.tva_due) ? `<b>${money(r.tva_due)}</b> <span class="small dim">due</span>` : `${money(r.credit)} <span class="small dim">crédit</span>`;
  el.innerHTML = `<div class="tiles">${tile("Périodes vérifiées", cnt(P.length, "int"), `${sy.a_regulariser || 0} à régulariser`, "var(--cyan)")}
    ${tile("Lignes rejetées", cnt(sy.rejetees || 0, "int"), `sur ${sy.lignes || 0} lignes de l'équipe`, "var(--coral)")}
    ${tile("Oublis relevés au GL", cnt(sy.oublis || 0, "int"), "paiements ou encaissements non déclarés", "var(--saff)")}
    ${tile("Régularisation nette", cnt(reg), reg > 0 ? "complément de TVA à payer" : reg < 0 ? "TVA payée en trop / crédit sous-évalué" : "aucune", reg ? "var(--coral)" : "var(--mint)")}</div>
  <div class="glass panel"><header><h2>Analyse rectifiée par période</h2><div class="sp"></div>${inj}<button class="small" onclick="dl(this,'/api/dossiers/${S.did}/tva-verifiee.xlsx')">${ic("doc")} Exporter (Excel)</button></header>
  <div class="tablewrap"><table class="decl tvav"><thead><tr><th rowspan="2">Période</th><th colspan="2" class="grp-h">Équipe <span class="dim">(Grand Livre)</span></th><th colspan="2" class="grp-h">Corrections</th><th colspan="3" class="grp-h">Rectifié</th><th rowspan="2">Déclaré</th><th rowspan="2" class="n">Régularisation</th><th rowspan="2">Statut</th></tr>
    <tr><th class="n">Exigible</th><th class="n">Déductible</th><th class="n">Rejets</th><th class="n">Oublis</th><th class="n">Exigible</th><th class="n">Déductible</th><th class="n">Résultat</th></tr></thead><tbody>
    ${P.map((p) => `<tr class="click ${p === cur ? "sel" : ""}" onclick="S.tvap='${p.periode}';route()"><td><b>${esc(p.libelle)}</b><div class="small dim">${esc(p.fichiers.join(", ") || "—")}</div></td>
      <td class="n">${money(p.equipe.exigible)}<div class="small dim">GL ${money(p.gl.exigible)}</div></td><td class="n">${money(p.equipe.deductible)}<div class="small dim">GL ${money(p.gl.deductible)}</div></td>
      <td class="n ${Number(p.rejets.deductible) + Number(p.rejets.exigible) ? "crit" : ""}">${money(Number(p.rejets.deductible) + Number(p.rejets.exigible))}<div class="small dim">${p.rejets.nb} ligne(s)</div></td>
      <td class="n ${Number(p.oublis.deductible) + Number(p.oublis.exigible) ? "warn" : ""}">${Number(p.oublis.exigible) ? `+${money(p.oublis.exigible)} exig.` : ""}${Number(p.oublis.deductible) ? `<div>+${money(p.oublis.deductible)} déd.</div>` : Number(p.oublis.exigible) ? "" : "0,00"}</td>
      <td class="n">${money(p.rectifie.exigible)}</td><td class="n">${money(p.rectifie.deductible)}</td><td class="n" data-tip="Crédit antérieur reporté : ${esc(money(p.rectifie.credit_anterieur))}">${res(p.rectifie)}</td>
      <td class="n">${res(p.reference)}<div class="small dim">${ref(p)}</div></td><td class="n ${Math.abs(Number(p.regularisation)) > 50 ? "crit" : "ok"}"><b>${money(p.regularisation)}</b></td>
      <td><span class="pill ${VST[p.statut] || "p-mute"}">${esc(p.statut)}</span></td></tr>`).join("")}</tbody></table></div>
  <p class="small muted">Rectifié = relevé de l'équipe − lignes rejetées + oublis relevés au Grand Livre, avec report du crédit d'une période sur l'autre. Régularisation = résultat rectifié − déclaration déposée par EDI (à défaut, déclaration préparée par l'équipe) : positive, un complément de TVA est dû.</p></div>
  <div class="glass panel"><header><h2>${esc(cur.libelle)} — lignes de l'équipe</h2><div class="sp"></div>
    <div class="seg">${[["pb", "À traiter"], ["Rejetée", "Rejetées"], ["À justifier", "À justifier"], ["all", "Toutes"]].map(([k, lab]) => `<button class="${f === k ? "on" : ""}" onclick="S.tvaf='${k}';route()">${lab}</button>`).join("")}</div></header>
    ${lines.length ? `<div class="tablewrap" style="max-height:460px"><table><thead><tr><th>Sens</th><th>Tiers</th><th>Facture</th><th>Paiement</th><th class="n">HT</th><th class="n">Taux</th><th class="n">TVA</th><th>Statut</th><th>Motifs</th><th>Grand Livre</th></tr></thead><tbody>
    ${lines.map((l) => `<tr><td>${l.sens === "DED" ? "Déduction" : "Encaissement"}</td><td>${esc(l.tiers)}<div class="small dim">${esc(l.ice || "ICE —")}</div></td><td>${esc(l.numero)}<div class="small dim">${dfr(l.date_facture)}</div></td><td>${dfr(l.date_reglement)}<div class="small dim">${esc(l.mode)}</div></td>
      <td class="n">${money(l.ht)}</td><td class="n">${l.taux && l.taux !== "None" ? esc(l.taux) + " %" : "—"}</td><td class="n"><b>${money(l.tva)}</b></td><td><span class="pill ${LST[l.statut]}">${esc(l.statut)}</span></td>
      <td class="small">${esc(l.motifs.join(" ; "))}</td><td class="small dim">${esc(l.gl || "non trouvé")}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">Aucune ligne dans ce filtre.</p>`}</div>
  <div class="glass panel"><header><h2>${esc(cur.libelle)} — oublis relevés au Grand Livre (${oub.length})</h2></header>
    ${oub.length ? `<div class="tablewrap" style="max-height:360px"><table><thead><tr><th>Sens</th><th>Date</th><th>Tiers</th><th>Pièce</th><th>Libellé</th><th class="n">Payé / encaissé</th><th class="n">TVA</th></tr></thead><tbody>
    ${oub.map((o) => `<tr><td>${o.sens === "DED" ? "TVA non déduite" : "TVA non déclarée"}</td><td>${dfr(o.date)}</td><td>${esc(o.tiers)}<div class="small dim">${esc(o.compte)}</div></td><td>${esc(o.piece)}</td><td>${esc(o.libelle)}</td><td class="n">${money(o.montant_paye)}</td><td class="n"><b>${money(o.tva)}</b></td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">Aucun paiement ni encaissement du Grand Livre absent des relevés de l'équipe sur cette période.</p>`}</div>`;
  anomalyBlock(el, D, (a) => pageOf(a) === "tva-verifiee", false);
}

async function secTvaImport(el, D) {
  const rows = D.resultat.importations?.rows || [];
  const tot = (k) => rows.reduce((a, r) => a + Number(r[k]), 0);
  el.innerHTML = `<div class="tiles">${tile("Dossiers d'import", cnt(rows.length, "int"))}${tile("Achats importés", cnt(tot("cout")), "HT", "var(--blue)")}${tile("TVA de douane (34552800)", cnt(tot("tva_douane")), "", "var(--cyan)")}${tile("TVA des frais d'approche", cnt(tot("tva_autres")), "transit, magasinage", "var(--violet)")}</div>
  <div class="glass panel"><header><h2>Dossiers d'importation</h2></header>${rows.length ? `<div class="tablewrap"><table><thead><tr><th>Date</th><th>Journal</th><th>Pièces</th><th class="n">Achats HT</th><th class="n">TVA douane</th><th class="n">TVA frais</th><th>Douane citée</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td>${dfr(r.date)}</td><td>${esc(r.journal)}</td><td class="small">${esc(r.pieces.join(", "))}</td><td class="n">${money(r.cout)}</td><td class="n ${Number(r.tva_douane) ? "" : "warn"}">${money(r.tva_douane)}</td><td class="n">${money(r.tva_autres)}</td><td>${r.douane ? stPill("Oui") : `<span class="pill p-mute">Non</span>`}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">Aucune opération d'importation détectée (journal ou libellé « import », « DUM », « douane »).</p>`}</div>`;
  anomalyBlock(el, D, (a) => pageOf(a) === "tva-import", false);
}

async function secEffets(el, D) {
  const L = D.resultat.loi6921 || {}, ef = (L[S.side]?.effets) || [];
  const circ = ef.filter((e) => e.statut === "En circulation"), sum = (l) => l.reduce((a, e) => a + Number(e.montant), 0);
  el.innerHTML = `<div class="filters"><div class="seg"><button class="${S.side === "fournisseurs" ? "on" : ""}" onclick="S.side='fournisseurs';route()">Effets émis (fournisseurs)</button><button class="${S.side === "clients" ? "on" : ""}" onclick="S.side='clients';route()">Effets reçus (clients)</button></div></div>
  <div class="tiles">${tile("Effets suivis", cnt(ef.length, "int"))}${tile("En circulation", cnt(sum(circ)), `${circ.length} effet(s) non encore débités`, "var(--saff)")}${tile("Dénoués", cnt(sum(ef.filter((e) => e.statut === "Dénoué"))), "débités sur le relevé", "var(--mint)")}
    ${tile("Circulation moyenne", `<b>${ef.length ? Math.round(ef.reduce((a, e) => a + e.jours_circulation, 0) / ef.length) : "—"} j</b>`, "entre remise et débit", "var(--blue)")}</div>
  <div class="glass panel"><header><h2>Effets de commerce (LCN)</h2></header>${ef.length ? `<div class="tablewrap"><table><thead><tr><th>Tiers</th><th>Libellé</th><th>Remise</th><th>Débit banque</th><th class="n">Jours</th><th class="n">Montant</th><th>Statut</th></tr></thead><tbody>
    ${ef.sort((a, b) => b.jours_circulation - a.jours_circulation).map((e) => `<tr><td>${esc(e.tiers)}<div class="small dim">${esc(e.compte)} → ${esc(e.compte_effet)}</div></td><td>${esc(e.libelle)}</td><td>${dfr(e.emission)}</td><td>${dfr(e.denouement)}</td><td class="n ${e.jours_circulation > 120 ? "crit" : ""}">${e.jours_circulation}</td><td class="n">${money(e.montant)}</td><td><span class="pill ${e.statut === "Dénoué" ? "p-ok" : e.jours_circulation > 120 ? "p-crit" : "p-warn"}">${esc(e.statut)}</span></td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">Aucun effet détecté (comptes ${S.side === "fournisseurs" ? "4415" : "3425"}).</p>`}
  <p class="small muted">Pour les délais de paiement, la date retenue est celle du débit de l'effet en banque et non celle de sa remise.</p></div>`;
  anomalyBlock(el, D, (a) => pageOf(a) === "effets", false);
}

const MST = { "Rapproché": "ok", "Écart": "crit", "Relevé manquant": "warn", "Sans mouvement": "mute", "Sans relevé importé": "warn" };
async function secBanqueMensuel(el, D) {
  const G = D.resultat.banque_mensuelle?.comptes || [];
  if (S.bacc && !G.find((g) => g.compte === S.bacc)) S.bacc = null;
  const cur = G.find((g) => g.compte === S.bacc) || G[0];
  el.innerHTML = `<div class="tiles">${tile("Comptes bancaires", cnt(G.length, "int"), `${G.filter((g) => !g.releve).length} sans relevé importé`, "var(--cyan)")}
    ${tile("Mois rapprochés", cnt(G.reduce((a, g) => a + g.nb_rapproches, 0), "int"), "", "var(--mint)")}${tile("Mois à traiter", cnt(G.reduce((a, g) => a + g.nb_a_traiter, 0), "int"), "écart ou relevé manquant", "var(--coral)")}
    ${canC() ? `<div class="tile glass link" onclick="bankDialog()"><i class="accent" style="--c:var(--blue)"></i><span>Importer un relevé</span><b>${ic("upload")}</b><small>ou déposez-le dans le dossier comtpa</small></div>` : ""}</div>
  <div class="glass panel"><header><h2>Grille de rapprochement</h2><div class="sp"></div><span class="small"><span class="pill p-ok">Rapproché</span> <span class="pill p-crit">Écart</span> <span class="pill p-warn">Relevé manquant</span> <span class="pill p-mute">Sans mouvement</span></span></header>
    ${G.length ? `<div class="tablewrap"><table class="mgrid"><thead><tr><th>Compte</th>${(G[0].mois || []).map((m) => `<th>${esc(m.libelle.split(" ")[0])}</th>`).join("")}</tr></thead><tbody>
    ${G.map((g) => `<tr class="click ${g === cur ? "sel" : ""}" onclick="S.bacc='${g.compte}';route()"><td><b>${esc(g.compte)}</b><div class="small dim">${g.releve ? "relevé importé" : "aucun relevé"}</div></td>${g.mois.map((m) => `<td><span class="mc m-${MST[m.statut] || "mute"}" data-tip="${esc(m.libelle)} — ${esc(m.statut)}${m.ecart_solde ? " · écart solde " + esc(money(m.ecart_solde)) : ""}"></span></td>`).join("")}</tr>`).join("")}</tbody></table></div>` : `<p class="muted">Aucun compte 514x mouvementé.</p>`}</div>
  ${cur ? `<div class="glass panel"><header><h2>Compte ${esc(cur.compte)} — détail par mois</h2><div class="sp"></div><span class="small muted">Solde d'ouverture comptable ${dh(cur.solde_ouverture_gl)}</span></header>
    <div class="tablewrap"><table><thead><tr><th>Mois</th><th class="n">Encaissements GL</th><th class="n">Encaissements relevé</th><th class="n">Décaissements GL</th><th class="n">Décaissements relevé</th><th class="n">Solde fin GL</th><th class="n">Solde fin relevé</th><th class="n">Écart solde</th><th>Statut</th></tr></thead><tbody>
    ${cur.mois.map((m) => `<tr><td>${esc(m.libelle)}${m.releve_dernier_jour ? `<div class="small dim">relevé au ${dfr(m.releve_dernier_jour)}</div>` : ""}</td><td class="n">${money(m.gl_encaissements)}</td><td class="n">${z2(m.releve_encaissements)}</td><td class="n">${money(m.gl_decaissements)}</td><td class="n">${z2(m.releve_decaissements)}</td>
      <td class="n">${money(m.gl_solde_fin)}</td><td class="n">${z2(m.releve_solde_fin)}</td><td class="n ${m.ecart_solde && Math.abs(Number(m.ecart_solde)) > 0.05 ? "crit" : ""}">${z2(m.ecart_solde)}</td><td><span class="pill p-${MST[m.statut] === "crit" ? "crit" : MST[m.statut] === "ok" ? "ok" : MST[m.statut] === "warn" ? "warn" : "mute"}">${esc(m.statut)}</span></td></tr>`).join("")}</tbody></table></div></div>` : ""}`;
  anomalyBlock(el, D, (a) => pageOf(a) === "banque-mensuel", false);
}
const z2 = (v) => (v === null || v === undefined ? `<span class="dim">—</span>` : money(v));

async function secCaisse(el, D) {
  const C = D.resultat.caisse_decouvert || { banques: [], caisses: [] }, com = D.resultat.tva_commissions?.rows || [];
  el.innerHTML = `<div class="tiles">${tile("Comptes à découvert", cnt(C.banques.filter((b) => b.jours_debiteurs).length, "int"), `sur ${C.banques.length} compte(s)`, "var(--saff)")}
    ${tile("Jours de caisse négative", cnt(C.caisses.reduce((a, c) => a + c.jours_crediteurs, 0), "int"), "doit rester à 0", "var(--coral)")}
    ${tile("Mois de commissions en écart", cnt(com.filter((r) => !r.ok).length, "int"), "TVA attendue 10 %", "var(--violet)")}</div>
  <div class="cols"><div class="glass panel"><header><h2>Banques</h2></header><table><thead><tr><th>Compte</th><th class="n">Jours débiteurs</th><th class="n">Solde le plus bas</th><th>Date</th><th class="n">Agios (6311)</th></tr></thead><tbody>
    ${C.banques.map((b) => `<tr><td>${esc(b.compte)}</td><td class="n ${b.jours_debiteurs ? "warn" : ""}">${b.jours_debiteurs}</td><td class="n ${Number(b.solde_min) < 0 ? "crit" : ""}">${money(b.solde_min)}</td><td>${dfr(b.date_min)}</td><td class="n">${money(b.agios_periode)}</td></tr>`).join("") || `<tr><td colspan="5" class="muted">Aucun compte bancaire.</td></tr>`}</tbody></table></div>
  <div class="glass panel"><header><h2>Caisses</h2></header><table><thead><tr><th>Compte</th><th class="n">Solde de fin</th><th class="n">Jours en négatif</th><th>État</th></tr></thead><tbody>
    ${C.caisses.map((c) => `<tr><td>${esc(c.compte)}</td><td class="n">${money(c.solde_fin)}</td><td class="n ${c.jours_crediteurs ? "crit" : ""}">${c.jours_crediteurs}</td><td>${c.jours_crediteurs ? `<span class="pill p-crit">Créditrice</span>` : `<span class="pill p-ok">Conforme</span>`}</td></tr>`).join("") || `<tr><td colspan="4" class="muted">Aucune caisse (5161).</td></tr>`}</tbody></table></div></div>
  <div class="glass panel"><header><h2>TVA sur commissions bancaires (10 %)</h2></header>${com.length ? `<div class="tablewrap" style="max-height:360px"><table><thead><tr><th>Compte</th><th>Mois</th><th class="n">Commissions</th><th class="n">TVA comptabilisée</th><th class="n">Taux effectif</th><th>Contrôle</th></tr></thead><tbody>
    ${com.map((r) => `<tr><td>${esc(r.compte)}</td><td>${mlab(r.mois)} ${r.mois.slice(0, 4)}</td><td class="n">${money(r.commissions)}</td><td class="n">${money(r.tva)}</td><td class="n">${r.taux === null ? "—" : String(r.taux).replace(".", ",") + " %"}</td><td>${!r.ok ? `<span class="pill p-warn">Écart</span>` : `<span class="pill p-ok">OK</span>`}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">Aucune commission bancaire (6147) sur la période.</p>`}</div>`;
  anomalyBlock(el, D, (a) => pageOf(a) === "caisse", false);
}

async function secPaie(el, D) {
  const rows = D.resultat.social?.rows || [];
  const late = rows.filter((r) => r.statut === "Réglé en retard"), unpaid = rows.filter((r) => r.statut === "Non réglé");
  el.innerHTML = `<div class="tiles">${tile("Échéances suivies", cnt(rows.length, "int"), "CNSS/AMO et IR", "var(--cyan)")}${tile("Réglées en retard", cnt(late.length, "int"), "majorations dues", "var(--saff)")}
    ${tile("Non réglées à échéance", cnt(unpaid.length, "int"), dh(unpaid.reduce((a, r) => a + Number(r.reste), 0)), "var(--coral)")}</div>
  <div class="glass panel"><header><h2>Échéances sociales et fiscales de la paie</h2></header>${rows.length ? `<div class="tablewrap"><table><thead><tr><th>Organisme</th><th>Mois de paie</th><th class="n">Montant dû</th><th>Échéance</th><th>Dernier paiement</th><th class="n">Reste</th><th class="n">Retard</th><th>Statut</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td><b>${esc(r.code)}</b><div class="small dim">${esc(r.libelle)}</div></td><td>${esc(r.mois_libelle)}</td><td class="n">${money(r.montant)}</td><td>${dfr(r.echeance)}</td><td>${dfr(r.dernier_paiement)}</td><td class="n">${Number(r.reste) ? money(r.reste) : ""}</td><td class="n ${r.jours_retard ? "warn" : ""}">${r.jours_retard ? r.jours_retard + " j" : ""}</td>
      <td><span class="pill ${r.statut === "Non réglé" ? "p-crit" : r.statut === "Réglé en retard" ? "p-warn" : r.statut === "À régler" ? "p-info" : "p-ok"}">${esc(r.statut)}</span></td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">Aucune charge sociale (4441, 4443, 4445) ni IR (44525) comptabilisé.</p>`}
  <p class="small muted">Échéances : CNSS/AMO avant le 10 du mois suivant ; IR retenu à la source avant la fin du mois suivant. Les paiements sont affectés au mois le plus ancien.</p></div>`;
  anomalyBlock(el, D, (a) => pageOf(a) === "paie", false);
}

async function secQualite(el, D) {
  const N = D.resultat.numerotation?.series || [], H = D.resultat.comptes_habituels?.habitudes || [];
  const pred = (a) => pageOf(a) === "qualite";
  el.innerHTML = `<div class="tiles">${tile("Points de qualité ouverts", cnt(D.anomalies.filter((a) => pred(a) && isOpenA(a)).length, "int"), "", "var(--saff)")}
    ${tile("Factures de vente manquantes", cnt(N.reduce((a, s) => a + s.trous.length, 0), "int"), `${N.length} série(s) analysée(s)`, "var(--coral)")}
    ${tile("Tiers suivis", cnt(H.length, "int"), "compte habituel identifié", "var(--blue)")}</div>
  <div class="cols"><div class="glass panel"><header><h2>Numérotation des factures de vente</h2></header>${N.length ? `<table><thead><tr><th>Série</th><th class="n">Du</th><th class="n">Au</th><th class="n">Factures</th><th>Numéros manquants</th></tr></thead><tbody>
    ${N.map((s) => `<tr><td><b>${esc(s.serie)}</b></td><td class="n">${s.premier}</td><td class="n">${s.dernier}</td><td class="n">${s.nb}</td><td>${s.trous.length ? `<span class="crit">${esc(s.trous.slice(0, 20).join(", "))}${s.trous.length > 20 ? "…" : ""}</span>` : `<span class="ok">aucun</span>`}${s.doublons.length ? `<div class="small warn">doublons : ${esc(s.doublons.join(", "))}</div>` : ""}</td></tr>`).join("")}</tbody></table>` : `<p class="muted">Aucun numéro de facture reconnu dans les libellés (format attendu « FA-2026/0001 »).</p>`}</div>
  <div class="glass panel"><header><h2>Compte habituel par tiers</h2></header>${H.length ? `<div class="tablewrap" style="max-height:330px"><table><thead><tr><th>Tiers</th><th>Compte habituel</th><th class="n">Factures</th><th class="n">Part</th></tr></thead><tbody>
    ${H.map((h) => `<tr><td>${esc(h.tiers)}</td><td>${esc(h.compte_habituel)}</td><td class="n">${h.factures}</td><td class="n">${h.part} %</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">Pas assez d'historique (3 factures minimum par tiers).</p>`}</div></div>`;
  anomalyBlock(el, D, pred, true);
}

// ------------------------------- comptes & sécurité --------------------------
const POLICY = [[/.{12,}/, "12 caractères minimum"], [/[a-z]/, "une minuscule"], [/[A-Z]/, "une majuscule"], [/\d/, "un chiffre"], [/[^A-Za-z0-9]/, "un caractère spécial"]];
function strength(p) { return POLICY.filter(([re]) => re.test(p)).length + (p.length >= 16 ? 1 : 0); }
function genPwd(n = 20) {
  const sets = ["abcdefghijkmnpqrstuvwxyz", "ABCDEFGHJKLMNPQRSTUVWXYZ", "23456789", "!#$%&*+-=?@^_~"], all = sets.join("");
  const rnd = (m) => { const a = new Uint32Array(1); crypto.getRandomValues(a); return a[0] % m; };
  const out = sets.map((x) => x[rnd(x.length)]);
  while (out.length < n) out.push(all[rnd(all.length)]);
  for (let i = out.length - 1; i > 0; i--) { const j = rnd(i + 1); [out[i], out[j]] = [out[j], out[i]]; }
  return out.join("");
}
function pwdFields(withOld = true) {
  return `${withOld ? `<label>Mot de passe actuel<input name="ancien" type="password" autocomplete="current-password" required></label>` : ""}
    <label>Nouveau mot de passe<span style="display:flex;gap:.4rem"><input name="nouveau" id="np" type="password" autocomplete="new-password" required minlength="12" style="flex:1">
      <button type="button" class="small" onclick="const v=genPwd();$('#np').value=v;$('#np2').value=v;$('#np').type='text';pwdMeter()">Générer</button></span></label>
    <label>Confirmer<input name="confirm" id="np2" type="password" autocomplete="new-password" required></label>
    <div class="meter"><i id="pm"></i></div><ul class="pol" id="pol">${POLICY.map(([, l]) => `<li>${l}</li>`).join("")}<li>ne contient ni votre identifiant ni un mot courant</li></ul>`;
}
function pwdMeter() {
  const p = $("#np")?.value || "", s = strength(p), m = $("#pm");
  if (m) { m.style.width = (s / 6) * 100 + "%"; m.style.background = s >= 6 ? "var(--mint)" : s >= 4 ? "var(--saff)" : "var(--coral)"; }
  $$("#pol li").forEach((li, i) => li.classList.toggle("ok", i < POLICY.length ? POLICY[i][0].test(p) : !!p));
}
async function submitPwd(f) {
  if (f.get("nouveau") !== f.get("confirm")) throw new Error("Les deux saisies ne correspondent pas");
  await api("/api/password", { method: "POST", json: { ancien: f.get("ancien"), nouveau: f.get("nouveau") } });
  S.user.must_change = false; localStorage.setItem("usr", JSON.stringify(S.user));
}
function renderChangePwd() {
  killScenes();
  $("#app").innerHTML = `<div class="login"><div class="art" style="display:grid;place-items:center"><div class="claim" style="position:static;max-width:30rem;padding:2rem">
    <div class="lockup"><img src="/static/logo.svg" alt=""><h1>Akalim<span>Audit</span></h1></div>
    <p>Pour sécuriser votre accès, choisissez un mot de passe personnel avant de continuer. Les autres sessions ouvertes avec l'ancien mot de passe seront fermées.</p></div></div>
    <div class="box"><form id="cp" class="glass"><h2>${ic("shield")} Nouveau mot de passe</h2><p class="small muted" style="margin:0">Compte <b>${esc(S.user.username)}</b> — ${ROLE_LAB[S.user.role] || ""}</p>
    ${pwdFields(true)}<button class="primary">Enregistrer et continuer</button><button type="button" class="small" onclick="logout()">Se déconnecter</button></form></div></div>`;
  $("#np").oninput = pwdMeter;
  $("#cp").onsubmit = async (e) => { e.preventDefault(); try { await submitPwd(new FormData(e.target)); toast("Mot de passe enregistré"); nav(isAdmin() ? "#/admin" : "#/"); } catch (er) { toast(er.message, true); } };
}
function accountDialog() {
  modal(`<h2>${ic("key")} Mon compte — ${esc(S.user.username)}</h2><p class="small muted" style="margin:0">${ROLE_LAB[S.user.role]}. Changer le mot de passe ferme vos autres sessions.</p>${pwdFields(true)}`,
    async (f) => { await submitPwd(f); toast("Mot de passe modifié"); }, "Changer le mot de passe");
  $("#np").oninput = pwdMeter;
}
function showSecret(title, username, pwd) {
  // Fenêtre dédiée, indépendante de la boîte de dialogue commune (qui se ferme/réouvre pendant le rafraîchissement de la page)
  document.getElementById("secretdlg")?.remove();
  const d = document.createElement("dialog");
  d.id = "secretdlg";
  d.innerHTML = `<form method="dialog" class="secret-body"><h2>${ic("shield")} ${esc(title)}</h2>
    <p class="small muted">Notez ce mot de passe provisoire et transmettez-le par un canal sûr. Il ne sera plus affiché ; l'utilisateur devra le changer à sa première connexion.</p>
    <div class="secret"><span class="small muted">Identifiant</span><b>${esc(username)}</b><span class="small muted">Mot de passe provisoire</span><code id="sec" style="user-select:all;font-size:1.05rem">${esc(pwd)}</code></div>
    <div class="act"><button type="button" id="seccopy">${ic("copy")} Copier</button><button class="primary" value="close">J'ai noté le mot de passe</button></div></form>`;
  document.body.appendChild(d);
  d.querySelector("#seccopy").onclick = () => navigator.clipboard?.writeText(`${username} / ${pwd}`).then(() => toast("Copié"), () => toast("Copie impossible : sélectionnez le texte", true));
  d.addEventListener("close", () => d.remove());
  d.showModal();
}
async function renderAdmin() {
  await loadGlobals();
  const [users, pub] = await Promise.all([api("/api/admin/users"), api("/api/admin/public-url").catch(() => ({}))]);
  $("#app").innerHTML = topbar() + `<main class="wrap"><div class="sechead"><div><div class="crumb">AkalimAudit › Administration</div><h1>Utilisateurs et accès</h1></div><div class="sp"></div>
    <button class="primary" onclick="userDialog()">${ic("users")} Créer un compte</button></div>
  <div class="tiles rise">${tile("Comptes actifs", `<b>${users.filter((u) => u.actif).length}</b>`, `${users.length} au total`, "var(--cyan)")}
    ${tile("Administrateurs", `<b>${users.filter((u) => u.role === "ADMIN" && u.actif).length}</b>`, "gèrent les comptes, ne valident pas", "var(--violet)")}
    ${tile("Sessions ouvertes", `<b>${users.reduce((a, u) => a + u.sessions, 0)}</b>`, "expirent après 4 h d'inactivité", "var(--blue)")}
    ${tile("Adresse publique", `<b style="font-size:.95rem;word-break:break-all">${pub.url ? `<a href="${esc(pub.url)}" target="_blank" rel="noopener">${esc(pub.url.replace("https://", ""))}</a>` : "tunnel arrêté"}</b>`, "adresse fixe (ngrok)", "var(--mint)")}</div>
  <div class="glass panel"><header><h2>Comptes</h2></header><div class="tablewrap"><table><thead><tr><th>Identifiant</th><th>Nom</th><th>Rôle</th><th>État</th><th>Dernière connexion</th><th>Mot de passe changé</th><th class="n">Sessions</th><th></th></tr></thead><tbody>
  ${users.map((u) => `<tr><td><b>${esc(u.username)}</b></td><td>${esc(u.nom)}</td>
    <td><select data-role="${u.id}">${["ADMIN", "COMPTABLE", "VERIFICATEUR"].map((r) => `<option value="${r}" ${r === u.role ? "selected" : ""}>${ROLE_LAB[r]}</option>`).join("")}</select></td>
    <td>${!u.actif ? stPill("Rejeté").replace("Rejeté", "Désactivé") : u.locked_until && u.locked_until > new Date().toISOString() ? `<span class="pill p-crit">Verrouillé</span>` : u.must_change ? `<span class="pill p-warn">Mot de passe provisoire</span>` : `<span class="pill p-ok">Actif</span>`}</td>
    <td>${u.last_login ? dfr(u.last_login) + " " + u.last_login.slice(11, 16) : "—"}</td><td>${dfr(u.pwd_changed)}</td><td class="n">${u.sessions}</td>
    <td style="white-space:nowrap"><button class="small" onclick="resetUser(${u.id},'${esc(u.username)}')">Réinitialiser le mot de passe</button>
      ${u.sessions ? `<button class="small" onclick="killSessions(${u.id})">Fermer les sessions</button>` : ""}
      <button class="small ${u.actif ? "bad" : "good"}" onclick="toggleUser(${u.id},${u.actif ? 0 : 1})">${u.actif ? "Désactiver" : "Réactiver"}</button></td></tr>`).join("")}</tbody></table></div></div>
  <div class="glass panel"><header><h2>${ic("shield")} Protections actives</h2></header><div class="cols"><ul class="pol ok-list">
    <li>Mots de passe hachés PBKDF2-SHA256 (600 000 itérations), jamais stockés en clair</li><li>12 caractères minimum, majuscule, minuscule, chiffre et caractère spécial</li>
    <li>Mot de passe provisoire à changer à la première connexion</li><li>Compte verrouillé 15 minutes après 5 échecs ; 30 tentatives max. par adresse IP et par quart d'heure</li></ul>
    <ul class="pol ok-list"><li>Sessions : 4 h d'inactivité, 12 h maximum ; jetons stockés sous forme d'empreinte</li><li>HTTPS via tunnel chiffré, en-têtes HSTS, CSP, anti-iframe, no-referrer</li>
    <li>Import par chemin de dossier réservé au poste local ; documentation d'API désactivée</li><li>Toute action (connexion, création, réinitialisation…) tracée dans le journal d'audit chaîné</li></ul></div></div></main>`;
  $$("select[data-role]").forEach((sel) => (sel.onchange = async () => {
    try { await api(`/api/admin/users/${sel.dataset.role}`, { method: "PATCH", json: { role: sel.value } }); toast("Rôle modifié — sessions de l'utilisateur fermées"); } catch (e) { toast(e.message, true); }
    renderAdmin();
  }));
}
function userDialog() {
  modal(`<h2>${ic("users")} Créer un compte</h2>
    <div class="cols"><label>Identifiant<input name="username" required pattern="[a-z][a-z0-9._\-]{2,31}" placeholder="ex. s.benali" autocomplete="off"></label><label>Nom complet<input name="nom" required placeholder="ex. Sara Benali"></label></div>
    <label>Rôle<select name="role"><option value="COMPTABLE">Comptable — importe, justifie, prépare le brouillard</option><option value="VERIFICATEUR">Vérificateur — valide, rejette, vise la clôture</option><option value="ADMIN">Administrateur — gère les comptes</option></select></label>
    <p class="small muted" style="margin:0">Un mot de passe robuste de 20 caractères est généré automatiquement et affiché une seule fois.</p>`,
    async (f) => { const r = await api("/api/admin/users", { method: "POST", json: { username: f.get("username"), nom: f.get("nom"), role: f.get("role") } });
      setTimeout(() => { showSecret("Compte créé", r.username, r.password); renderAdmin().catch(() => {}); }, 80); }, "Créer le compte");
}
async function resetUser(id, name) {
  if (!confirm(`Réinitialiser le mot de passe de ${name} ? Ses sessions seront fermées.`)) return;
  let r;
  try { r = await api(`/api/admin/users/${id}/reset`, { method: "POST" }); } catch (e) { return toast(e.message, true); }
  showSecret("Mot de passe réinitialisé", r.username, r.password);
  renderAdmin().catch(() => {});
}
async function toggleUser(id, on) { try { await api(`/api/admin/users/${id}`, { method: "PATCH", json: { actif: !!on } }); toast(on ? "Compte réactivé" : "Compte désactivé"); } catch (e) { toast(e.message, true); } renderAdmin(); }
async function killSessions(id) { const r = await api(`/api/admin/users/${id}/sessions`, { method: "DELETE" }); toast(`${r.fermees} session(s) fermée(s)`); renderAdmin(); }

// ------------------------------- paramètres ---------------------------------
async function renderConfig() {
  await loadGlobals();
  const c = await api("/api/config"), L = c.rules.loi_69_21, T = c.rules.tva, A = c.rules.import_auto || {};
  $("#app").innerHTML = topbar() + `<main class="wrap"><div class="sechead"><div><div class="crumb">AkalimAudit › Paramètres</div><h1>Paramètres réglementaires</h1></div><div class="sp"></div><span class="small muted">version ${esc(c.rules.version)} · empreinte ${esc(c.hash)}</span></div>
  <div class="cols3 rise"><div class="glass panel"><header><h2>Loi 69-21</h2></header><table><tbody>
    <tr><td>Seuil de CA HT</td><td class="n">${dh(L.seuil_ca_ht_assujettissement_dh)}</td></tr><tr><td>Délai par défaut</td><td class="n">${L.delai_defaut_jours} j</td></tr>
    <tr><td>Plafond conventionnel / dérogatoire</td><td class="n">${L.plafond_conventionnel_jours} / ${L.plafond_derogatoire_jours} j</td></tr><tr><td>Majoration par mois supplémentaire</td><td class="n">${L.majoration_mois_supplementaire_pct} %</td></tr>
    ${L.taux_directeur_bam.map((t) => `<tr><td>Taux directeur BAM depuis le ${dfr(t.depuis)}</td><td class="n">${t.taux_pct} %</td></tr>`).join("")}</tbody></table></div>
  <div class="glass panel"><header><h2>TVA</h2></header><table><tbody><tr><td>Taux légaux</td><td class="n">${T.taux_standards.join(" · ")} %</td></tr><tr><td>Tolérance</td><td class="n">${T.tolerance_taux_points} pt</td></tr>
    <tr><td>Régime de déduction</td><td class="n">${esc(T.regime_deduction)}</td></tr><tr><td>Exclus « achat sans TVA »</td><td class="n">${T.prefixes_exoneres_achat.join(", ")}</td></tr></tbody></table></div>
  <div class="glass panel"><header><h2>Import automatique</h2></header><table><tbody><tr><td>Actif</td><td class="n">${A.actif ? "oui" : "non"}</td></tr><tr><td>Fréquence</td><td class="n">toutes les ${A.intervalle_secondes} s</td></tr>
    ${(S.sync?.dossiers || []).map((d) => `<tr><td colspan="2" class="small">${esc(d)}</td></tr>`).join("")}<tr><td>Dernier passage</td><td class="n">${ago(S.sync?.dernier?.date)}</td></tr>
    <tr><td>Sociétés exclues du reporting</td><td class="n">${esc((c.rules.reporting?.entites_exclues || []).join(", ") || "aucune")}</td></tr>
    <tr><td>Fichiers vus / importés</td><td class="n">${S.sync?.dernier?.fichiers_vus ?? "—"} / ${S.sync?.dernier?.importes?.length ?? "—"}</td></tr></tbody></table>
    ${(S.sync?.dernier?.erreurs || []).map((e) => `<p class="note">${esc(e.fichier.split(/[\\/]/).pop())} : ${esc(e.erreur)}</p>`).join("")}</div></div>
  <div class="glass panel"><header><h2>Fichier <code>config/rules_maroc.json</code></h2></header>
    ${canV() || isAdmin() ? `<p class="note">Toute modification est versionnée et tracée. Relancez ensuite l'analyse des dossiers.</p>` : `<p class="note">Lecture seule : seul le vérificateur peut modifier les paramètres.</p>`}
    <textarea id="cfg" rows="24" ${canV() || isAdmin() ? "" : "readonly"} style="font-family:Consolas,ui-monospace,monospace;font-size:.82rem">${esc(JSON.stringify(c.rules, null, 2))}</textarea>
    ${canV() || isAdmin() ? `<p><button class="primary" onclick="saveCfg()">Enregistrer les paramètres</button></p>` : ""}</div></main>`;
  stagger($(".cols3"));
}
async function saveCfg() {
  let j; try { j = JSON.parse($("#cfg").value); } catch (e) { return toast("JSON invalide : " + e.message, true); }
  try { await api("/api/config", { method: "PUT", json: j }); _rules = null; toast("Paramètres enregistrés"); renderConfig(); } catch (e) { toast(e.message, true); }
}

route();
// rafraîchit l'accueil quand l'import automatique a apporté de nouveaux fichiers
setInterval(async () => {
  if (!S.token || location.hash.replace(/^#\/?/, "") !== "" || $("dialog[open]")) return;
  const prev = S.sync?.dernier?.date; await loadGlobals(true);
  if (S.sync?.dernier?.date !== prev && S.sync?.dernier?.importes?.length) renderHome();
}, 120000);
