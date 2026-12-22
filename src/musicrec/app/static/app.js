// which one?: one page, vanilla JS. Talks to our API and to the iTunes Search API directly.
// Privacy: events are only queued and sent after "Agree and continue"; iTunes metadata (with preview URLs)
// stays in memory only; text from the server or iTunes is only ever set with textContent.
"use strict";

(() => {
  const $ = (id) => document.getElementById(id);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // ---------- storage (every access guarded: private mode can throw) ----------
  const store = {
    get(k) { try { return window.localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { window.localStorage.setItem(k, v); } catch { /* ignore */ } },
    del(k) { try { window.localStorage.removeItem(k); } catch { /* ignore */ } },
    json(k, dflt) {
      try { const v = JSON.parse(store.get(k)); return v ?? dflt; } catch { return dflt; }
    },
  };
  const K_CONSENT = "consent", K_QUEUE = "eventQueue", K_SAVED = "saved", K_SF = "storefront", K_LANG = "lang";

  // ---------- language (English / French; strings in i18n.js) ----------
  const I18N = window.I18N;
  function initialLang() {
    const saved = store.get(K_LANG);
    if (saved === "en" || saved === "fr") return saved;
    for (const l of navigator.languages || [navigator.language || "en"]) {  // the browser's first en/fr choice
      if (/^fr\b/i.test(l)) return "fr";
      if (/^en\b/i.test(l)) return "en";
    }
    return "en";
  }
  let lang = initialLang();
  const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  function t(key, vars) {
    const s = own(I18N[lang].ui, key) ? I18N[lang].ui[key] : key;
    return vars ? s.replace(/\{(\w+)\}/g, (m, k) => (own(vars, k) ? String(vars[k]) : m)) : s;
  }
  function tn(key, n, vars) {  // ".one"/".other" by the language's plural rule (French: 0 and 1 are singular)
    return t(`${key}.${new Intl.PluralRules(lang).select(n) === "one" ? "one" : "other"}`, { n, ...vars });
  }
  // The API's messages arrive in English; the two built from parts are matched by the format the server tried.
  function serverText(data) {
    if (!data || typeof data.error !== "string") return null;
    if (lang === "fr" && data.format_tried === "lines") return t("err.unreadableLines");
    if (lang === "fr" && data.format_tried === "table+lines") return t("err.unreadableTable");
    return own(I18N[lang].server, data.error) ? I18N[lang].server[data.error] : data.error;
  }
  const REASON_PATTERNS = ["Because you added {name}", "More from {name}"];
  // The server names a seed by its catalogue key (folded, lowercase); show it as the user typed it.
  const seedNames = new Map();
  function rememberSeedNames(list) {
    seedNames.clear();
    for (const s of list) {
      if (!s.key) continue;
      const [artist, title] = s.key.split("\t");
      if (!seedNames.has(title)) seedNames.set(title, s.title);
      if (!seedNames.has(artist)) seedNames.set(artist, s.artist);
    }
  }
  function reasonText(r) {
    if (typeof r !== "string") return r;
    const d = I18N[lang].reasons;
    if (own(d, r)) return d[r];
    for (const p of REASON_PATTERNS) {
      const [pre, post] = p.split("{name}");
      if (r.length > pre.length + post.length && r.startsWith(pre) && r.endsWith(post)) {
        const name = r.slice(pre.length, r.length - post.length);
        return d[p].replace("{name}", () => seedNames.get(name) || displayCase(name));
      }
    }
    return r;
  }
  // Catalogue keys are lowercase; a card iTunes could not match would otherwise read "did you know that ...".
  // Only all-lowercase text is touched, so "AC/DC" or "iPhone" stay as they are.
  function displayCase(s) {
    s = String(s || "");
    return s !== s.toLowerCase() ? s : s.replace(/(^|[\s(\[\-/"])(\p{Ll})/gu, (m, sep, c) => sep + c.toUpperCase());
  }
  function applyLang() {
    document.documentElement.lang = lang;
    document.documentElement.dataset.ui = lang;
    for (const e of document.querySelectorAll("[data-i18n]")) e.textContent = t(e.dataset.i18n);
    for (const e of document.querySelectorAll("[data-i18n-placeholder]")) e.placeholder = t(e.dataset.i18nPlaceholder);
    for (const e of document.querySelectorAll("[data-i18n-aria-label]")) e.setAttribute("aria-label", t(e.dataset.i18nAriaLabel));
    document.getElementById("lang-btn").lang = lang === "en" ? "fr" : "en";
    for (const a of document.querySelectorAll(".privacy-link")) a.href = lang === "fr" ? "/privacy#fr" : "/privacy";
  }
  applyLang();

  // ---------- DOM helpers ----------
  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }
  const ICONS = {
    play: { d: "M8 5v14l11-7z", fill: true },
    pause: { d: "M6 5h4v14H6zM14 5h4v14h-4z", fill: true },
    heart: { d: "M12 20s-7-4.4-8.9-8.6C1.8 8.4 3.8 5 7.1 5c1.9 0 3.4 1 4.9 2.8C13.5 6 15 5 16.9 5c3.3 0 5.3 3.4 4 6.4C19 15.6 12 20 12 20z" },
    x: { d: "M6 6l12 12M18 6 6 18" },
    note: { d: "M9 18V5l12-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM21 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z" },
  };
  function icon(name) {
    const NS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", ICONS[name].d);
    if (ICONS[name].fill) {
      svg.setAttribute("fill", "currentColor");
    } else {
      svg.setAttribute("fill", "none");
      svg.setAttribute("stroke", "currentColor");
      svg.setAttribute("stroke-width", "2");
      svg.setAttribute("stroke-linecap", "round");
      svg.setAttribute("stroke-linejoin", "round");
    }
    svg.append(p);
    return svg;
  }
  function setStatus(id, text) { $(id).textContent = text || ""; }
  function showError(id, message, lines) {
    const box = $(id);
    box.replaceChildren(el("span", null, message));
    if (lines && lines.length) {
      box.append(el("p", null, t("err.badLines")));
      const ul = el("ul");
      for (const l of lines.slice(0, 3)) ul.append(el("li", "mono", String(l)));
      box.append(ul);
    }
    box.hidden = false;
  }
  // After a row is removed the list is redrawn: keep the keyboard on the next row's button, not on <body>.
  function focusRow(ul, i, fallbackId) {
    const btns = ul.querySelectorAll(".icon-btn");
    (btns[Math.min(i, btns.length - 1)] || $(fallbackId)).focus();
  }
  function hideError(id) { $(id).hidden = true; $(id).replaceChildren(); }

  // ---------- screens ----------
  const SCREENS = ["consent", "import", "check", "picks", "saved", "survey"];
  function show(name) {
    if (name !== "picks") audio.pause();  // no control on the other screens could stop it
    for (const s of SCREENS) $("screen-" + s).hidden = s !== name;
    $("saved-btn").hidden = name === "consent";
    window.scrollTo(0, 0);
    const h = $("screen-" + name).querySelector("h1");
    if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); }
  }
  // localStorage.consent is "agreed:<version>" or "declined:<version>"; a choice made for another version of
  // the notice doesn't count, so the consent screen comes back when the notice changes.
  let serverVersion = null;
  function consent() {
    const v = store.get(K_CONSENT) || "";
    const i = v.indexOf(":");
    if (i < 0 || serverVersion === null || v.slice(i + 1) !== serverVersion) return null;
    const choice = v.slice(0, i);
    return choice === "agreed" || choice === "declined" ? choice : null;
  }

  // ---------- storefront ----------
  const sfSelect = $("storefront");
  const savedSf = store.get(K_SF);
  if (savedSf && [...sfSelect.options].some((o) => o.value === savedSf)) sfSelect.value = savedSf;
  sfSelect.addEventListener("change", () => store.set(K_SF, sfSelect.value));
  const storefront = () => sfSelect.value;

  // ---------- server calls; a sleeping server gets up to 60 s to wake ----------
  async function fetchWake(url, opts, statusId, retryAll5xx) {
    const deadline = Date.now() + 60000;
    for (;;) {
      let r = null;
      try { r = await fetch(url, opts); } catch { r = null; }
      const retry = r === null || (retryAll5xx ? r.status >= 500 : r.status === 503 || r.status === 504);
      if (!retry || Date.now() >= deadline) {
        setStatus(statusId, "");
        if (r === null) throw new Error("network");
        return r;
      }
      setStatus(statusId, t("status.waking"));
      await sleep(4000);
    }
  }
  async function readJson(r) { try { return await r.json(); } catch { return null; } }
  const jsonPost = (body) => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

  // ---------- event queue ----------
  let current = { listId: null, slots: [] };
  const logging = () => consent() === "agreed" && current.listId !== null;
  function uuid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    const b = crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 0x0f) | 0x40; b[8] = (b[8] & 0x3f) | 0x80;
    const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
    return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
  }
  function logEvent(type, position, value) {
    if (!logging()) return;
    const q = store.json(K_QUEUE, []);
    q.push({ event_id: uuid(), list_id: current.listId, position, type,
             value: value === undefined ? null : value, client_ts: new Date().toISOString() });
    store.set(K_QUEUE, JSON.stringify(q.slice(-2000)));
  }
  let flushing = false;
  async function flush() {
    if (flushing || consent() !== "agreed") return;
    const batch = store.json(K_QUEUE, []).slice(0, 100);
    if (!batch.length) return;
    flushing = true;
    try {
      const r = await fetch("/api/events", { method: "POST", keepalive: true,
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ events: batch }) });
      // 204: stored. 403: refused for good, never retry it. Anything else: keep and retry later.
      if (r.status === 204 || r.status === 403) {
        const sent = new Set(batch.map((e) => e.event_id));
        store.set(K_QUEUE, JSON.stringify(store.json(K_QUEUE, []).filter((e) => !sent.has(e.event_id))));
      }
    } catch { /* offline: retry on the next tick */ } finally {
      flushing = false;
    }
  }
  setInterval(flush, 5000);
  // play_progress is only reported on pause/end, so report what was heard so far before leaving
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") { reportProgress(); flush(); }
  });
  window.addEventListener("pagehide", () => { reportProgress(); flush(); });

  // ---------- consent ----------
  $("consent-agree").addEventListener("click", async () => {
    hideError("consent-error");
    const ref = new URLSearchParams(location.search).get("ref");
    const btn = $("consent-agree");
    btn.disabled = true;
    try {
      const r = await fetchWake("/api/consent", jsonPost(ref ? { ref: ref.slice(0, 64) } : {}), "consent-status", false);
      const data = await readJson(r);
      if (r.status === 409) {  // preview mode: no contact address published yet, so the study is closed
        showError("consent-error", t("err.studyClosed"));
        return;
      }
      if (!r.ok || !data || typeof data.consent_version !== "string") throw new Error(String(r.status));
      serverVersion = data.consent_version;
      store.set(K_CONSENT, "agreed:" + serverVersion);
      show("import");
    } catch {
      showError("consent-error", t("err.consentNetwork"));
    } finally {
      btn.disabled = false;
    }
  });
  // Withdraw a consent cookie that may have outlived localStorage (e.g. iOS purges storage after 7 days). Lists
  // are safe even if this never arrives: /api/recommend only stores with log: true, sent only after "agreed".
  $("consent-decline").addEventListener("click", async () => {
    store.set(K_CONSENT, "declined:" + (serverVersion || ""));
    store.del(K_QUEUE);
    show("import");
    await fetchWake("/api/decline", jsonPost({}), "boot-status", false).catch(() => {});
  });

  // ---------- import ----------
  const tabs = ["paste", "deezer", "search"];
  function selectTab(name) {
    for (const t of tabs) {
      const on = t === name;
      $("tab-" + t).setAttribute("aria-selected", String(on));
      $("tab-" + t).tabIndex = on ? 0 : -1;
      $("panel-" + t).hidden = !on;
    }
  }
  tabs.forEach((t, i) => {
    $("tab-" + t).addEventListener("click", () => selectTab(t));
    $("tab-" + t).addEventListener("keydown", (e) => {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      const next = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
      selectTab(next);
      $("tab-" + next).focus();
    });
  });

  let importing = false;
  async function postImport(form) {
    if (importing) return;
    importing = true;
    hideError("import-error");
    setStatus("import-status", t("status.reading"));
    try {
      const r = await fetchWake("/api/import", { method: "POST", body: form }, "import-status", false);
      const data = await readJson(r);
      if (r.ok && data && Array.isArray(data.songs)) {
        setStatus("import-status", "");
        showCheck(data);
      } else {
        setStatus("import-status", "");
        showError("import-error", serverText(data) || t("err.generic", { status: r.status }), data && data.bad_lines);
      }
    } catch {
      setStatus("import-status", "");
      showError("import-error", t("err.network"));
    } finally {
      importing = false;
    }
  }
  $("paste-go").addEventListener("click", () => {
    const text = $("paste-text").value;
    if (!text.trim()) { showError("import-error", t("err.pasteEmpty")); return; }
    const f = new FormData();
    f.append("text", text);
    postImport(f);
  });
  $("upload-file").addEventListener("change", () => {
    const file = $("upload-file").files[0];
    if (!file) return;
    $("upload-file").value = "";  // picking the same file again must fire "change" again
    if (file.size > 1000000) { showError("import-error", t("err.fileTooLarge")); return; }
    const f = new FormData();
    f.append("file", file, file.name);
    postImport(f);
  });
  $("deezer-go").addEventListener("click", () => {
    const url = $("deezer-url").value.trim();
    if (!url) { showError("import-error", t("err.deezerEmpty")); return; }
    const f = new FormData();
    f.append("deezer_url", url);
    postImport(f);
  });

  // ---------- iTunes (browser-side, about 20 calls a minute at most) ----------
  const callTimes = [];
  async function itunesTurn() {
    for (;;) {
      const now = Date.now();
      while (callTimes.length && now - callTimes[0] >= 60000) callTimes.shift();
      if (callTimes.length < 20) { callTimes.push(now); return; }
      await sleep(60000 - (now - callTimes[0]) + 50);
    }
  }
  async function itunesSearch(term, limit) {
    await itunesTurn();
    const u = new URL("https://itunes.apple.com/search");
    u.search = new URLSearchParams({ term, entity: "song", limit: String(limit), country: storefront() }).toString();
    const r = await fetch(u.toString());
    if (!r.ok) throw new Error("itunes " + r.status);
    const data = await r.json();
    return Array.isArray(data.results) ? data.results : [];
  }

  // Search tab: pick songs one by one, then send them through /api/import as a two-column table.
  const picked = [];
  function renderPicked() {
    const ul = $("search-picked");
    ul.replaceChildren();
    picked.forEach((s, i) => {
      const li = el("li");
      const txt = el("div", "grow");
      txt.append(el("div", "t", s.title), el("div", "a", s.artist));
      const rm = el("button", "icon-btn");
      rm.type = "button";
      rm.setAttribute("aria-label", t("remove", { title: s.title }));
      rm.append(icon("x"));
      rm.addEventListener("click", () => { picked.splice(i, 1); renderPicked(); focusRow(ul, i, "search-q"); });
      li.append(txt, rm);
      ul.append(li);
    });
    $("picked-count").textContent = `(${picked.length})`;
    $("search-go").disabled = picked.length === 0;
  }
  const tr = t;  // the results loop below names each iTunes result `t`
  let searchNo = 0;
  $("search-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = $("search-q").value.trim();
    if (!q) return;
    hideError("import-error");
    setStatus("import-status", t("status.searching"));
    const ul = $("search-results");
    ul.replaceChildren();
    const mine = ++searchNo;
    try {
      const results = await itunesSearch(q, 8);
      if (mine !== searchNo) return;  // a newer search is running: its results are the ones to show
      setStatus("import-status", results.length ? "" : t("status.noSongs"));
      for (const t of results) {
        if (!t.trackName || !t.artistName) continue;
        const li = el("li");
        const txt = el("div", "grow");
        txt.append(el("div", "t", t.trackName), el("div", "a", t.artistName));
        const add = el("button", "btn btn-secondary btn-small search-add", tr("add"));
        add.type = "button";
        add.dataset.title = t.trackName;
        add.dataset.artist = t.artistName;
        add.setAttribute("aria-label", tr("add.aria", { title: t.trackName, artist: t.artistName }));
        add.addEventListener("click", () => {
          if (!picked.some((p) => p.artist === t.artistName && p.title === t.trackName)) {
            picked.push({ artist: t.artistName, title: t.trackName });
            renderPicked();
          }
          add.disabled = true;
          add.textContent = tr("added");
        });
        li.append(txt, add);
        ul.append(li);
      }
    } catch {
      if (mine !== searchNo) return;
      setStatus("import-status", "");
      showError("import-error", t("err.itunes"));
    }
  });
  $("search-go").addEventListener("click", () => {
    const clean = (s) => s.replace(/[\t\r\n]+/g, " ");
    const rows = ["artist\ttitle", ...picked.map((s) => `${clean(s.artist)}\t${clean(s.title)}`)];
    const f = new FormData();
    f.append("text", rows.join("\n"));
    postImport(f);
  });

  // ---------- check your songs ----------
  let songs = [];
  let importInfo = null;
  function showCheck(data) {
    songs = data.songs.slice();
    importInfo = data;
    renderNotes();
    renderCheck();
    hideError("check-error");
    show("check");
  }
  function renderNotes() {
    const notes = $("check-notes");
    notes.replaceChildren();
    if (!importInfo) { notes.hidden = true; return; }
    if (importInfo.truncated) notes.append(el("p", null, t("check.truncated", { n: importInfo.songs.length })));
    const sk = importInfo.skipped || { count: 0, lines: [] };
    if (sk.count > 0) {
      notes.append(el("p", null, tn("check.skipped", sk.count)));
      const ul = el("ul");
      for (const l of (sk.lines || []).slice(0, 3)) ul.append(el("li", "mono", String(l)));
      notes.append(ul);
    }
    notes.hidden = notes.childElementCount === 0;
  }
  function renderCheck() {
    const matched = songs.filter((s) => s.key).length;
    $("check-summary").textContent = t("check.summary", { matched, total: songs.length });
    const ul = $("check-list");
    ul.replaceChildren();
    songs.forEach((s, i) => {
      const li = el("li");
      const txt = el("div", "grow");
      txt.append(el("div", "t", s.title), el("div", "a", s.artist));
      const tag = s.key ? el("span", "tag tag-ok", t("tag.ok")) : el("span", "tag tag-no", t("tag.no"));
      const rm = el("button", "icon-btn");
      rm.type = "button";
      rm.setAttribute("aria-label", t("remove", { title: s.title }));
      rm.append(icon("x"));
      rm.addEventListener("click", () => { songs.splice(i, 1); renderCheck(); focusRow(ul, i, "check-back"); });
      li.append(txt, tag, rm);
      ul.append(li);
    });
    $("get-picks").disabled = songs.length === 0;
  }
  $("check-back").addEventListener("click", () => show("import"));

  $("get-picks").addEventListener("click", async () => {
    const btn = $("get-picks");
    btn.disabled = true;
    hideError("check-error");
    setStatus("check-status", t("status.finding"));
    try {
      rememberSeedNames(songs);
      const body = { songs: songs.map((s) => ({ artist: s.artist, title: s.title })), storefront: storefront(),
                     log: consent() === "agreed" };
      const r = await fetchWake("/api/recommend", jsonPost(body), "check-status", true);
      const data = await readJson(r);
      if (r.ok && data && Array.isArray(data.slots)) {
        setStatus("check-status", "");
        showPicks(data);
      } else {
        setStatus("check-status", "");
        showError("check-error", serverText(data) || t("err.genericRetry", { status: r.status }));
      }
    } catch {
      setStatus("check-status", "");
      showError("check-error", t("err.noAnswer"));
    } finally {
      btn.disabled = songs.length === 0;
    }
  });

  // ---------- picks ----------
  const meta = new Map();      // `${storefront}|${artist}\t${title}` -> iTunes result or null. Memory only.
  const inflight = new Map();
  const audio = new Audio();
  audio.preload = "none";
  let playing = null;          // {position, card, reported}
  const slotKey = (s) => `${s.artist}\t${s.title}`;

  // <itunes-match>
  function foldText(s) {
    return String(s || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
  }
  function mainArtist(s) {
    const f = foldText(s).replace(/\s*[(\[]?\b(feat\.?|ft\.?|featuring)\s.*$/, "");
    return f.split(/,\s|\s&\s|\sx\s|\sand\s/)[0].trim();
  }
  function coreTitle(s) {
    return foldText(s).replace(/[(\[][^)\]]*[)\]]?/g, "").split(" - ")[0].split("/")[0]
      .replace(/\s+(feat\.?|ft\.?|featuring)\s.*$/, "")
      .replace(/[^\p{L}\p{N}\s]/gu, "").replace(/\s+/g, " ").trim();  // "harder, better" = "harder better"
  }
  function sameTitle(x, y) {  // equal, or one is the other plus more words ("one more time" ~ "one more time edit")
    const a = coreTitle(x), b = coreTitle(y);
    return a !== "" && b !== "" && (a === b || a.startsWith(b + " ") || b.startsWith(a + " "));
  }
  // The first iTunes result with the slot's artist AND title, or null: a near miss would play, link and save a
  // different song than the one logged, so it counts as "No preview found".
  function pickResult(slot, results) {
    const a = foldText(slot.artist), first = mainArtist(slot.artist);
    return results.find((r) => r && (foldText(r.artistName) === a || mainArtist(r.artistName) === first)
      && sameTitle(r.trackName, slot.title)) || null;
  }
  // </itunes-match>

  function lookup(slot) {
    const k = `${storefront()}|${slotKey(slot)}`;
    if (meta.has(k)) return Promise.resolve(meta.get(k));
    if (inflight.has(k)) return inflight.get(k);
    const p = itunesSearch(`${slot.artist} ${slot.title}`, 5).then((res) => {
      const t = pickResult(slot, res);  // anything but the same song counts as "not found"
      const m = t ? { trackName: t.trackName, artistName: t.artistName, artworkUrl100: t.artworkUrl100,
                      previewUrl: t.previewUrl, trackViewUrl: t.trackViewUrl } : null;
      meta.set(k, m);
      return m;
    }).finally(() => inflight.delete(k));
    inflight.set(k, p);
    return p;
  }

  function savedList() { return store.json(K_SAVED, []); }
  function updateSavedCount() { $("saved-count").textContent = String(savedList().length); }

  function reportProgress() {
    if (!playing) return;
    let heard = 0;
    for (let i = 0; i < audio.played.length; i++) heard += audio.played.end(i) - audio.played.start(i);
    const delta = Math.round((heard - playing.reported) * 10) / 10;
    if (delta > 0) {
      playing.reported += delta;
      logEvent("play_progress", playing.position, delta);
    }
  }
  function setPlayIcon(card, isPlaying) {
    const b = card.querySelector(".play-btn");
    b.replaceChildren(icon(isPlaying ? "pause" : "play"));
    b.dataset.playing = String(isPlaying);
    b.setAttribute("aria-label", t(isPlaying ? "play.pause" : "play.play", { title: card.dataset.title }));
  }
  // Media events arrive late: by then another card may be starting, and its icon must not flip back to "play".
  audio.addEventListener("pause", () => { reportProgress(); if (playing && audio.paused) setPlayIcon(playing.card, false); });
  audio.addEventListener("ended", () => { reportProgress(); if (playing) setPlayIcon(playing.card, false); });
  audio.addEventListener("playing", () => { if (playing) setPlayIcon(playing.card, true); });

  // Every button says which song it acts on: a screen reader would otherwise read 20 identical "Save" buttons.
  function labelCard(card) {
    const title = card.dataset.title;
    card.querySelector(".save-btn").setAttribute("aria-label", t("save", { title }));
    card.querySelector(".skip-btn").setAttribute("aria-label", t("skip", { title }));
    const pb = card.querySelector(".play-btn");
    pb.setAttribute("aria-label", pb.disabled ? t("play.loading")
      : t(pb.dataset.playing === "true" ? "play.pause" : "play.play", { title }));
    const img = card.querySelector(".art");
    if (img.getAttribute("src")) img.alt = t("cover", { title });
  }

  function play(card, position, m) {
    if (playing && playing.position === position && audio.src === m.previewUrl) {
      if (audio.paused) {
        logEvent("play", position);
        setPlayIcon(card, true);
        audio.play().catch(() => setPlayIcon(card, false));
      } else {
        audio.pause();
      }
      return;
    }
    if (playing) { reportProgress(); setPlayIcon(playing.card, false); }
    audio.pause();
    playing = { position, card, reported: 0 };
    audio.src = m.previewUrl;
    logEvent("play", position);
    setPlayIcon(card, true);  // feedback while the preview buffers
    audio.play().catch(() => setPlayIcon(card, false));
  }

  function fillCard(card, slot, m) {
    const pos = slot.position;
    const playBtn = card.querySelector(".play-btn");
    if (m) {
      card.dataset.match = "exact";
      if (m.trackName && m.artistName) {  // same song (checked by pickResult): show Apple's capitalisation
        card.querySelector(".card-title").textContent = m.trackName;
        card.querySelector(".card-artist").textContent = m.artistName;
        card.dataset.title = m.trackName;
        card.dataset.artist = m.artistName;
        labelCard(card);
      }
      if (m.artworkUrl100) {
        const img = card.querySelector(".art");
        img.addEventListener("error", () => { if (img.src !== m.artworkUrl100) img.src = m.artworkUrl100; }, { once: true });
        img.addEventListener("load", () => img.classList.add("loaded"), { once: true });
        img.src = m.artworkUrl100.replace("100x100bb", "200x200bb");
        img.alt = t("cover", { title: card.dataset.title });
      }
      if (m.trackViewUrl) {
        const a = card.querySelector(".apple-badge");
        a.href = m.trackViewUrl;
        a.hidden = false;
        card.dataset.url = m.trackViewUrl;
      }
    }
    if (m && m.previewUrl) {
      playBtn.disabled = false;
      setPlayIcon(card, false);
      playBtn.onclick = () => play(card, pos, m);
    } else {
      card.dataset.match = card.dataset.match || "none";
      playBtn.hidden = true;  // a play button that never works reads as broken; the text says why instead
      card.querySelector(".no-preview").hidden = false;
      logEvent("no_preview", pos);
    }
  }

  const lookupObserver = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      const card = e.target;
      lookupObserver.unobserve(card);
      const slot = current.slots[Number(card.dataset.position)];
      const listAtStart = current.listToken;
      lookup(slot).then((m) => { if (current.listToken === listAtStart) fillCard(card, slot, m); })
        .catch(() => { if (current.listToken === listAtStart) setTimeout(() => lookupObserver.observe(card), 10000); });
    }
  }, { rootMargin: "300px 0px" });

  const impressionTimers = new Map();
  const impressionObserver = new IntersectionObserver((entries) => {
    for (const e of entries) {
      const card = e.target;
      if (e.isIntersecting && e.intersectionRatio >= 0.5) {
        if (impressionTimers.has(card)) continue;
        impressionTimers.set(card, setTimeout(() => {
          impressionTimers.delete(card);
          impressionObserver.unobserve(card);
          logEvent("impression", Number(card.dataset.position));
        }, 1000));
      } else if (impressionTimers.has(card)) {
        clearTimeout(impressionTimers.get(card));
        impressionTimers.delete(card);
      }
    }
  }, { threshold: [0, 0.5] });

  function toggleSaved(card, on) {
    const k = card.dataset.key;
    let list = savedList().filter((s) => s.k !== k);
    if (on) list.push({ k, artist: card.dataset.artist, title: card.dataset.title, url: card.dataset.url || "" });
    store.set(K_SAVED, JSON.stringify(list));
    updateSavedCount();
  }

  // Apple's official "Listen on Apple Music" artwork, unmodified (Apple: never draw your own badge)
  function appleBadge(href) {
    const a = el("a", "apple-badge");
    if (href) a.href = href;
    a.target = "_blank";
    a.rel = "noopener";
    const img = document.createElement("img");
    img.src = "/static/apple-music-badge.svg";
    img.alt = "Listen on Apple Music";
    a.append(img);
    return a;
  }

  function buildCard(slot) {
    const card = el("li", "card");
    card.dataset.position = String(slot.position);
    card.dataset.key = slotKey(slot);
    card.dataset.title = slot.title;
    card.dataset.artist = slot.artist;

    const top = el("div", "card-top");
    // the cover is the play control: play, save and skip plus the Apple Music badge then fit one row at 360px
    const art = el("div", "art-wrap");
    const ph = el("span", "art-ph");
    ph.append(icon("note"));
    const img = el("img", "art");
    img.alt = "";
    img.width = 72; img.height = 72;
    img.loading = "lazy";
    img.decoding = "async";
    // transparent until iTunes gives a cover (the note shows meanwhile); not `hidden`: a lazy image that is
    // display:none never loads
    const playBtn = el("button", "play-btn");
    playBtn.type = "button";
    playBtn.disabled = true;
    playBtn.append(icon("play"));
    art.append(ph, img, playBtn);
    const text = el("div", "card-text");
    card.dataset.reason = slot.reason || "";
    const title = el("p", "card-title", displayCase(slot.title));
    const artist = el("p", "card-artist", displayCase(slot.artist));
    text.append(title, artist, el("p", "card-reason", reasonText(slot.reason)));
    top.append(art, text);

    const actions = el("div", "card-actions");

    const saveBtn = el("button", "icon-btn save-btn");
    saveBtn.type = "button";
    // every card starts unsaved, even a pick saved from an earlier list: otherwise it couldn't earn its team a
    // save in this list. Saving it again only de-duplicates it in the Saved list.
    saveBtn.setAttribute("aria-pressed", "false");
    saveBtn.append(icon("heart"));

    const skipBtn = el("button", "icon-btn skip-btn");
    skipBtn.type = "button";
    skipBtn.setAttribute("aria-pressed", "false");
    skipBtn.append(icon("x"));

    saveBtn.addEventListener("click", () => {
      const on = saveBtn.getAttribute("aria-pressed") !== "true";
      saveBtn.setAttribute("aria-pressed", String(on));
      logEvent(on ? "save" : "unsave", slot.position);
      toggleSaved(card, on);
      if (on && skipBtn.getAttribute("aria-pressed") === "true") {
        skipBtn.setAttribute("aria-pressed", "false");
        card.classList.remove("skipped");
      }
    });
    skipBtn.addEventListener("click", () => {
      const on = skipBtn.getAttribute("aria-pressed") !== "true";
      skipBtn.setAttribute("aria-pressed", String(on));
      card.classList.toggle("skipped", on);
      if (on) logEvent("skip", slot.position);
    });

    const apple = appleBadge("");
    apple.hidden = true;
    apple.addEventListener("click", () => logEvent("open_apple", slot.position));

    const noPreview = el("span", "no-preview", t("noPreview"));
    noPreview.hidden = true;

    actions.append(saveBtn, skipBtn, el("span", "spacer"), noPreview, apple);
    card.append(top, actions);
    labelCard(card);
    return card;
  }

  function showPicks(data) {
    reportProgress();  // the "pause" event comes too late: `playing` and the list are replaced below
    audio.pause();
    playing = null;
    for (const t of impressionTimers.values()) clearTimeout(t);
    impressionTimers.clear();
    lookupObserver.disconnect();
    impressionObserver.disconnect();
    current = { listId: typeof data.list_id === "string" ? data.list_id : null,
                slots: [], listToken: Symbol("list") };
    for (const s of data.slots) current.slots[s.position] = s;
    const banner = $("picks-banner");
    banner.dataset.raw = data.banner || "";
    banner.textContent = reasonText(data.banner || "");
    banner.hidden = !data.banner;
    const ol = $("cards");
    ol.replaceChildren();
    show("picks");
    for (const s of data.slots) {
      const card = buildCard(s);
      ol.append(card);
      lookupObserver.observe(card);
      impressionObserver.observe(card);
    }
  }
  $("picks-saved").addEventListener("click", () => showSaved());
  $("picks-new").addEventListener("click", () => show("import"));

  // ---------- saved ----------
  let lastScreen = "import";
  function showSaved() {
    lastScreen = SCREENS.find((s) => !$("screen-" + s).hidden) || "import";
    if (lastScreen === "saved") lastScreen = "import";
    const list = savedList();
    const ul = $("saved-list");
    ul.replaceChildren();
    for (const s of list) {
      const li = el("li");
      const txt = el("div", "grow");
      txt.append(el("div", "t", s.title), el("div", "a", s.artist));
      li.append(txt);
      if (typeof s.url === "string" && s.url.startsWith("https://")) {
        li.append(appleBadge(s.url));
      }
      ul.append(li);
    }
    $("saved-empty").hidden = list.length > 0;
    $("copy-list").disabled = list.length === 0;
    setStatus("copy-status", "");
    setStatus("delete-status", "");
    show("saved");
  }
  $("saved-btn").addEventListener("click", showSaved);
  $("saved-back").addEventListener("click", () => show(lastScreen));

  $("copy-list").addEventListener("click", async () => {
    const list = savedList();
    const text = list.map((s) => `${s.artist} - ${s.title}`).join("\n");
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const ta = el("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      document.body.append(ta);
      ta.select();
      try { document.execCommand("copy"); } catch { /* ignore */ }
      ta.remove();
    }
    setStatus("copy-status", tn("copied", list.length));
  });

  async function deleteMyData() {
    if (!window.confirm(t("delete.confirm"))) return;
    try {
      const r = await fetch("/api/me", { method: "DELETE" });
      if (r.status !== 204) throw new Error(String(r.status));
    } catch {
      for (const id of ["delete-status", "consent-status"]) {
        setStatus(id, t("delete.failed"));
      }
      return;
    }
    for (const k of [K_CONSENT, K_QUEUE, K_SAVED]) store.del(k);
    current = { listId: null, slots: [] };
    updateSavedCount();
    $("cards").replaceChildren();
    show("consent");
    setStatus("delete-status", "");
    setStatus("consent-status", t("delete.done"));
  }
  $("delete-data").addEventListener("click", deleteMyData);
  $("consent-delete").addEventListener("click", deleteMyData);

  // ---------- language switch: static text, then whatever is already on screen ----------
  function relabel() {
    renderNotes();
    if (!$("screen-check").hidden) renderCheck();
    renderPicked();
    for (const b of document.querySelectorAll(".search-add")) {
      b.textContent = t(b.disabled ? "added" : "add");
      b.setAttribute("aria-label", t("add.aria", { title: b.dataset.title, artist: b.dataset.artist }));
    }
    const banner = $("picks-banner");
    banner.textContent = reasonText(banner.dataset.raw || "");
    for (const card of document.querySelectorAll("#cards .card")) {
      card.querySelector(".card-reason").textContent = reasonText(card.dataset.reason);
      card.querySelector(".no-preview").textContent = t("noPreview");
      labelCard(card);
    }
  }
  $("lang-btn").addEventListener("click", () => {
    lang = lang === "en" ? "fr" : "en";
    store.set(K_LANG, lang);
    applyLang();
    relabel();
  });

  // ---------- start ----------
  $("home-btn").addEventListener("click", () => {
    const c = consent();
    show(c === "agreed" || c === "declined" ? "import" : "consent");
  });
  updateSavedCount();
  (async () => {
    let st = null;
    try {
      const r = await fetchWake("/api/status", { cache: "no-store" }, "boot-status", false);
      if (r.ok) st = await readJson(r);
    } catch { /* offline: treated as no saved choice */ }
    if (st && typeof st.consent_version === "string") serverVersion = st.consent_version;
    let c = consent();
    if (c === "agreed" && st && st.consented === false) {  // cookie gone or consent outdated: ask again
      store.del(K_CONSENT);
      c = null;
    }
    if (c === "declined" && st && st.consented === true) {
      fetchWake("/api/decline", jsonPost({}), "boot-status", false).catch(() => {});  // not awaited: don't block boot
    }
    $("boot-status").hidden = true;
    show(c ? "import" : "consent");
    flush();
  })();
})();
