// Keeps the page live: shows agents and answers as they happen, and changes pages without reloading.
// Everything still works as plain links and forms without this file.
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  let source, turns = {}, busyForm = null;

  // --- small helpers
  const toast = (text) => {
    const t = $("#toast");
    t.textContent = text;
    t.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => (t.hidden = true), 6000);
  };
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.textContent = text;
    return n;
  };
  const chatKey = () => $("#chat")?.dataset.key;
  const atEnd = (m) => m.scrollHeight - m.scrollTop - m.clientHeight < 80;
  const toEnd = () => { const m = $("#msgs"); if (m) m.scrollTop = m.scrollHeight; };

  // --- the answer while it is being written
  const draw = () => {
    const live = $("#live"), t = turns[chatKey()], msgs = $("#msgs");
    if (!live) return;
    const busy = !!(t && t.busy);
    $("#stop").hidden = !busy;
    $("#send").hidden = busy;
    if (!busy) return void live.replaceChildren();
    const stick = atEnd(msgs);
    if (!live.firstChild) {
      const bubble = el("div", "msg");
      bubble.append(el("ol", "steps"), el("div", "text"), el("div", "pulse", "Thinking"));
      live.append(bubble);
    }
    const ol = $(".steps", live);
    ol.replaceChildren(...t.steps.map((x) => el("li", "", x)));
    $(".text", live).textContent = t.text;
    $(".pulse", live).textContent = t.text ? "Writing" : t.steps.length ? "Working" : "Thinking";
    if (stick) toEnd();
  };
  const refreshChat = async (key) => {
    const r = await fetch("/chat/" + key);
    if (!r.ok || chatKey() !== key) return;
    const box = el("div");
    box.innerHTML = await r.text(); // our own page, escaped by the server
    $("#msgs").replaceWith($("#msgs", box));
    draw();
    toEnd();
  };

  // --- what the dashboard sends
  const connect = () => {
    if (source || document.hidden) return;
    source = new EventSource("/live");
    source.onmessage = (m) => {
      const d = JSON.parse(m.data);
      document.body.classList.remove("offline");
      for (const [id, html] of Object.entries(d.parts || {})) {
        const n = document.getElementById(id);
        if (n && n.innerHTML !== html && !n.contains(busyForm)) n.innerHTML = html;
      }
      for (const [key, t] of Object.entries(d.turns || {})) {
        const was = turns[key];
        turns[key] = t;
        if (key === chatKey() && !t.busy && was && was.busy) refreshChat(key);
        else if (key === chatKey()) draw();
      }
      tick();
    };
    source.onerror = () => document.body.classList.add("offline"); // the browser tries again by itself
  };
  document.addEventListener("visibilitychange", () => {
    // A browser allows only a few open connections to one address, so hidden tabs let theirs go.
    if (document.hidden) { source?.close(); source = null; } else connect();
  });
  const tick = () => document.querySelectorAll("[data-since]").forEach((n) => {
    const s = Math.max(0, Math.round(Date.now() / 1000 - n.dataset.since));
    n.textContent = s < 60 ? s + "s" : Math.floor(s / 60) + "m " + (s % 60) + "s";
  });
  setInterval(tick, 1000);

  // --- pages without reloading
  const show = async (r, push) => {
    const page = new DOMParser().parseFromString(await r.text(), "text/html");
    const main = $("#main", page), url = new URL(r.url);
    if (!main) return void (location.href = r.url);
    if (!r.ok) return toast($("p", main)?.textContent || "That did not work.");
    const typed = $("#say")?.value, same = $("#chat", page)?.dataset.key === chatKey();
    document.title = page.title;
    $("#main").replaceWith(main);
    main.scrollTop = 0;
    $("#nav").replaceWith($("#nav", page));
    $("#chat").replaceWith($("#chat", page));
    if (same && typed) $("#say").value = typed;
    if (push) history.pushState({}, "", url.pathname + url.search + push);
    draw();
    toEnd();
    tick();
    settle();
    const spot = push && push !== true && push.length > 1 && document.getElementById(push.slice(1));
    spot ? spot.scrollIntoView() : push ? scrollTo(0, 0) : 0;
  };
  const go = async (url, push) => {
    try { await show(await fetch(url), push); } catch { location.href = url; }
  };
  document.addEventListener("click", (ev) => {
    const copy = ev.target.closest("[data-copy]");
    if (copy) return void navigator.clipboard.writeText($("#" + copy.dataset.copy).textContent).then(() => toast("Copied. Now paste it into Claude Code."), () => toast("Could not copy. It is under “For your developer”."));
    const a = ev.target.closest("a");
    if (!a || ev.defaultPrevented || ev.button || ev.metaKey || ev.ctrlKey || ev.shiftKey) return;
    const to = new URL(a.getAttribute("href"), location.href); // a boat in the picture has no .pathname of its own
    if (to.origin !== location.origin || (to.pathname === location.pathname && to.hash)) return;
    ev.preventDefault();
    go(to.pathname + to.search, to.hash || "#");
  });
  addEventListener("popstate", () => go(location.pathname + location.search, ""));

  // --- forms
  const send = (form, by) => fetch(form.action, { method: "POST", body: new URLSearchParams(new FormData(form, by)) });
  const say = async (form, by) => {
    const text = by?.dataset.ask || $("#say").value.trim(), key = chatKey();
    if (!text || turns[key]?.busy) return;
    $("#say").value = text;
    const r = send(form, null);
    $("#say").value = "";
    $("#asks")?.remove();
    $("#msgs .offer")?.remove();
    $("#live").before(el("div", "msg you", text));
    turns[key] = { busy: true, steps: [], text: "" };
    draw();
    toEnd();
    const a = await r.catch(() => null);
    if (!a || !a.ok) {
      turns[key] = { busy: false, steps: [], text: "" };
      draw();
      $("#say").value = text;
      toast("Your message was not sent. Try again.");
    }
  };
  document.addEventListener("submit", async (ev) => {
    const form = ev.target, by = ev.submitter;
    ev.preventDefault();
    if (form.id === "ask") return say(form, by);
    if (busyForm) return;
    busyForm = form;
    by?.classList.add("going");
    try {
      const r = await send(form, by);
      busyForm = null;
      await show(r, "#");
    } catch {
      toast("CoFounder did not answer. Try again in a moment.");
    } finally {
      busyForm = null;
      by?.classList.remove("going");
    }
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.target.id === "say" && ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {
      ev.preventDefault();
      $("#ask").requestSubmit($("#send"));
    } else if (ev.key === "/" && !/^(TEXTAREA|INPUT|SELECT)$/.test(ev.target.tagName)) {
      ev.preventDefault();
      $("#say")?.focus();
    }
  });
  // Gets the conversation ready before you press Send: a session opens once you stay on a page, which costs nothing,
  // and it reads up on the subject as soon as you start to type or point at a question.
  const tell = (what) => fetch($("#ask").action.replace(/say$/, what), { method: "POST", redirect: "manual", body: new URLSearchParams({ key: $("#ask [name=key]").value }) }).catch(() => {});
  const told = {};
  const ready = (what) => {
    const key = what + chatKey();
    if (Date.now() - (told[key] || 0) < 120000 || turns[chatKey()]?.busy) return;
    told[key] = Date.now();
    tell(what);
  };
  const settle = () => {
    clearTimeout(settle.timer);
    settle.timer = setTimeout(() => document.hidden || ready("warm"), 1000);
  };
  document.addEventListener("input", (ev) => ev.target.id === "say" && ready("read"));
  document.addEventListener("pointerover", (ev) => ev.target.closest?.("#asks button") && ready("read"));
  document.addEventListener("click", (ev) => {
    if (ev.target.id === "stop") tell("stop");
  });

  document.body.classList.add("js");
  connect();
  toEnd();
  tick();
  settle();
})();
