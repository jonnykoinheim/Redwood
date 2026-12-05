// Team chat: renders messages, sends without reloading, and polls for new ones.
(function () {
  "use strict";
  const cfg = window.CHAT;
  const log = document.getElementById("chat-log");
  const form = document.getElementById("chat-form");
  if (!cfg || !log || !form) return;
  const box = form.querySelector("textarea");
  const btn = form.querySelector("button[type=submit]");
  const csrf = form.querySelector("[name=csrfmiddlewaretoken]").value;
  const empty = log.querySelector(".chat-empty");
  let lastId = cfg.lastId || 0;
  let lastDate = null;
  let lastSender = null;
  const seen = new Set();

  const nearBottom = () => log.scrollHeight - log.scrollTop - log.clientHeight < 120;
  const toBottom = () => { log.scrollTop = log.scrollHeight; };

  function add(m) {
    if (seen.has(m.id)) return;
    seen.add(m.id);
    if (empty) empty.hidden = true;
    if (m.date !== lastDate) {
      const d = document.createElement("div");
      d.className = "chat-day";
      d.textContent = m.date;
      log.appendChild(d);
      lastDate = m.date;
      lastSender = null;
    }
    const row = document.createElement("div");
    const grouped = lastSender === m.sender;
    row.className = "msg" + (m.mine ? " mine" : "") + (grouped ? " cont" : "");
    if (!grouped) {
      const av = document.createElement("span");
      av.className = "avatar sm";
      av.textContent = m.initials;
      row.appendChild(av);
    }
    const wrap = document.createElement("div");
    wrap.className = "msg-wrap";
    if (!grouped) {
      const meta = document.createElement("div");
      meta.className = "msg-meta";
      const who = document.createElement("b");
      who.textContent = m.mine ? "You" : m.sender;
      const t = document.createElement("span");
      t.textContent = m.time;
      meta.append(who, " ", t);
      wrap.appendChild(meta);
    }
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = m.body; // textContent keeps everything safe
    bubble.title = m.time;
    wrap.appendChild(bubble);
    row.appendChild(wrap);
    log.appendChild(row);
    lastSender = m.sender;
    if (m.id > lastId) lastId = m.id;
  }

  JSON.parse(document.getElementById("chat-data").textContent).forEach(add);
  toBottom();

  function setBadge(el, n) {
    if (!el) return;
    el.textContent = n;
    el.hidden = !n;
  }
  function updateBadges(unread, total) {
    document.querySelectorAll(".chat-item[data-convo]").forEach((a) => {
      setBadge(a.querySelector(".badge"), unread[a.dataset.convo] || 0);
    });
    const nav = document.querySelector('.nav a[data-tab="chat"]');
    if (nav) {
      let b = nav.querySelector(".badge");
      if (!b && total) { b = document.createElement("span"); b.className = "badge"; nav.appendChild(b); }
      setBadge(b, total);
    }
  }

  let polling = false;
  async function poll() {
    if (polling) return;
    polling = true;
    try {
      const res = await fetch(cfg.pollUrl + "?after=" + lastId, { credentials: "same-origin", cache: "no-store" });
      if (res.ok) {
        const data = await res.json();
        const stick = nearBottom();
        data.messages.forEach(add);
        if (data.messages.length && stick) toBottom();
        updateBadges(data.unread, data.total);
      }
    } catch (e) { /* offline for a moment; try again next tick */ }
    polling = false;
  }
  setInterval(() => { if (!document.hidden) poll(); }, 2500);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });

  async function send() {
    const body = box.value.trim();
    if (!body) return;
    btn.disabled = true;
    try {
      const res = await fetch(form.action, {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-Chat": "1", "X-CSRFToken": csrf },
        body: new URLSearchParams({ body }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || "Message not sent. Check your connection and try again.");
      box.value = "";
      grow();
      add(data.message);
      toBottom();
    } catch (err) {
      const t = document.createElement("div");
      t.className = "toast error";
      t.textContent = err.message;
      document.querySelector(".toasts").appendChild(t);
      setTimeout(() => t.remove(), 5000);
    } finally {
      btn.disabled = false;
      box.focus();
    }
  }

  form.addEventListener("submit", (e) => { e.preventDefault(); e.stopPropagation(); send(); }, true);
  box.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
  });
  function grow() { box.style.height = "auto"; box.style.height = Math.min(box.scrollHeight, 180) + "px"; }
  box.addEventListener("input", grow);
})();
