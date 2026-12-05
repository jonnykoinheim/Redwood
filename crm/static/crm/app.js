// Redwood Funding Network front-end: dialogs, toasts and live updates. No build step needed.
(function () {
  "use strict";

  // ---------- toasts
  const toastBox = () => document.querySelector(".toasts");
  function toast(text, kind = "info", ms = 4000, html = false) {
    const el = document.createElement("div");
    el.className = "toast " + kind;
    if (html) el.innerHTML = text; else el.textContent = text;
    toastBox().appendChild(el);
    if (ms) setTimeout(() => hideToast(el), ms);
    return el;
  }
  function hideToast(el) { el.classList.add("hide"); setTimeout(() => el.remove(), 350); }
  document.querySelectorAll(".toast[data-auto]").forEach((el) => setTimeout(() => hideToast(el), 5000));

  // ---------- dialogs (event delegation so it keeps working after live refresh)
  document.addEventListener("click", (e) => {
    const opener = e.target.closest("[data-open]");
    if (opener) {
      e.preventDefault();
      const dlg = document.getElementById(opener.dataset.open);
      if (!dlg) return;
      const form = dlg.querySelector("form");
      if (form) {
        form.reset();
        if (opener.dataset.action) form.action = opener.dataset.action;
      }
      dlg.querySelectorAll("[data-fill]").forEach((t) => {
        const v = opener.dataset[t.dataset.fill];
        if (v !== undefined) t.textContent = v;
      });
      dlg.querySelectorAll("[data-set]").forEach((input) => {
        const v = opener.dataset[input.dataset.set];
        if (v !== undefined) input.value = v;
      });
      dlg.showModal();
      const first = dlg.querySelector("[autofocus], input:not([type=hidden]), textarea, select");
      if (first) setTimeout(() => first.focus(), 30);
      return;
    }
    if (e.target.closest("[data-close]")) {
      e.preventDefault();
      e.target.closest("dialog").close();
      return;
    }
    if (e.target.tagName === "DIALOG") e.target.close(); // click on backdrop
  });

  // Picking a package fills in its price.
  document.addEventListener("change", (e) => {
    if (e.target.matches("select[data-price-target]")) {
      const opt = e.target.selectedOptions[0];
      const target = e.target.form.querySelector(e.target.dataset.priceTarget);
      if (opt && opt.dataset.price && target && !target.dataset.touched) target.value = opt.dataset.price;
    }
  });
  document.addEventListener("input", (e) => {
    if (e.target.matches("input[name=amount]")) e.target.dataset.touched = "1";
  });

  // Prevent double submits.
  document.addEventListener("submit", (e) => {
    const btn = e.submitter;
    if (btn && !btn.dataset.keep) setTimeout(() => (btn.disabled = true), 0);
  });

  // ---------- live updates
  const live = document.querySelector("#live");
  const dot = document.querySelector(".live");
  if (!live || !window.PULSE_URL) return;
  let version = null;
  let pendingToast = null;

  function userIsBusy() {
    if (document.querySelector("dialog[open]")) return true;
    const a = document.activeElement;
    if (a && a.matches("input, textarea, select") && a.type !== "search") return true;
    return [...live.querySelectorAll("textarea, input[type=text]")].some((el) => el.value && el.value !== el.defaultValue);
  }

  async function refresh() {
    const res = await fetch(location.href, { headers: { "X-Live": "1" }, credentials: "same-origin" });
    if (!res.ok || res.redirected) return;
    const doc = new DOMParser().parseFromString(await res.text(), "text/html");
    const fresh = doc.querySelector("#live");
    if (fresh) live.innerHTML = fresh.innerHTML;
    const navFresh = doc.querySelector(".nav");
    const nav = document.querySelector(".nav");
    if (navFresh && nav) nav.innerHTML = navFresh.innerHTML;
  }

  // ---------- team chat: unread badge + pop-up for new messages (the chat page polls on its own)
  const onChatPage = document.body.dataset.page === "chat";
  let lastChatId = null;
  function chatNotice(total, latest) {
    if (onChatPage) return;
    const nav = document.querySelector('.nav a[data-tab="chat"]');
    if (nav) {
      let b = nav.querySelector(".badge");
      if (!b && total) { b = document.createElement("span"); b.className = "badge"; nav.appendChild(b); }
      if (b) { b.textContent = total; b.hidden = !total; }
    }
    if (latest && lastChatId !== null && latest.id > lastChatId) {
      const el = document.createElement("a");
      el.className = "toast info chat-toast";
      el.href = latest.url;
      const who = document.createElement("b");
      who.textContent = latest.sender + " in " + latest.where;
      const body = document.createElement("span");
      body.textContent = latest.body;
      el.append(who, body);
      toastBox().appendChild(el);
      setTimeout(() => hideToast(el), 8000);
    }
    if (latest) lastChatId = Math.max(lastChatId || 0, latest.id);
    else if (lastChatId === null) lastChatId = 0;
  }

  async function poll() {
    try {
      const res = await fetch(window.PULSE_URL, { credentials: "same-origin", cache: "no-store" });
      if (!res.ok) throw new Error(res.status);
      const data = await res.json();
      const v = data.v;
      dot && dot.classList.remove("off");
      if ("chat" in data) chatNotice(data.chat, data.chat_latest);
      if (version !== null && v !== version && !onChatPage) {
        if (userIsBusy()) {
          if (!pendingToast) {
            pendingToast = toast('New updates from your team. <a href="" onclick="location.reload();return false">Refresh</a>', "info", 0, true);
          }
        } else {
          await refresh();
          if (pendingToast) { hideToast(pendingToast); pendingToast = null; }
          toast("Updated with your team's latest changes", "info", 2500);
        }
      }
      version = v;
    } catch (err) {
      dot && dot.classList.add("off");
    }
  }
  poll();
  setInterval(() => { if (!document.hidden) poll(); }, 5000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
})();
