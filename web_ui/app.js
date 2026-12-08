(() => {
  "use strict";

  const appState = {
    view: "overview",
    filter: "all",
    query: "",
    theme: "stone-heart",
    stateData: null,
    catalogGames: [],
    quickApps: [],
    robloxGames: [],
    latestGames: [],
    lastSyncStatus: "idle",
  };

  let toastTimer = null;
  let searchDebounce = null;

  const $ = (id) => document.getElementById(id);

  function showToast(msg) {
    const el = $("toast");
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.hidden = true;
    }, 2600);
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const j = await res.json();
        if (j && j.detail) detail = j.detail;
      } catch (_) {}
      throw new Error(detail);
    }
    return res.json();
  }

  function applyTheme(theme) {
    if (!["stone-heart", "harmonious", "ink"].includes(theme)) return;
    appState.theme = theme;
    document.documentElement.setAttribute("data-theme", theme);
    document.querySelectorAll("[data-theme-pick]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.themePick === theme);
    });
  }

  function setView(viewName) {
    appState.view = viewName;
    document.querySelectorAll(".view").forEach((el) => {
      el.classList.toggle("is-active", el.id === `view-${viewName}`);
    });
    document.querySelectorAll(".nav-btn, .mob-btn").forEach((btn) => {
      const on = btn.dataset.view === viewName;
      btn.classList.toggle("is-active", on);
      if (btn.hasAttribute("aria-selected")) {
        btn.setAttribute("aria-selected", on ? "true" : "false");
      }
    });

    if (viewName === "catalog") loadCatalog();
    if (viewName === "roblox") loadRoblox();
  }

  function setFilter(filter) {
    appState.filter = filter;
    document.querySelectorAll(".seg-btn[data-filter]").forEach((b) => {
      b.classList.toggle("is-active", b.dataset.filter === filter);
    });
    loadCatalog();
  }

  function makeEl(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function buildActionButton(g) {
    if (g.running) {
      const stopBtn = makeEl("button", "btn-danger-sm", "Stop");
      stopBtn.type = "button";
      stopBtn.addEventListener("click", () => stopGame(g.key));
      return stopBtn;
    }
    const runBtn = makeEl("button", "btn-primary btn-sm", "Start");
    runBtn.type = "button";
    runBtn.addEventListener("click", () => startGame(g));
    return runBtn;
  }

  function renderQuickList(containerId, items) {
    const ul = $(containerId);
    if (!ul) return;
    ul.replaceChildren();

    if (!items.length) {
      const li = makeEl("li", "quick-item");
      li.appendChild(makeEl("span", "quick-sub", "No items loaded"));
      ul.appendChild(li);
      return;
    }

    for (const g of items) {
      const li = makeEl("li", "quick-item");
      const meta = makeEl("div", "quick-meta");
      meta.appendChild(makeEl("span", "quick-name", g.name));
      const tagNote = g.roblox ? "Roblox" : g.exe;
      const subText = g.running ? `${tagNote} · ${g.uptime}` : tagNote;
      meta.appendChild(makeEl("span", "quick-sub", subText));

      const btns = makeEl("div", "quick-btns");
      btns.appendChild(buildActionButton(g));

      li.append(meta, btns);
      ul.appendChild(li);
    }
  }

  function renderActiveList() {
    const ul = $("active-process-list");
    if (!ul) return;
    ul.replaceChildren();

    const running = appState.stateData?.running_games || [];
    if (!running.length) {
      const li = makeEl("li", "quick-item");
      const meta = makeEl("div", "quick-meta");
      meta.appendChild(makeEl("span", "quick-name", "No active process"));
      meta.appendChild(makeEl("span", "quick-sub", "Start Firefox, Roblox, or any game"));
      li.appendChild(meta);
      ul.appendChild(li);
      return;
    }

    for (const r of running) {
      const li = makeEl("li", "quick-item");
      const meta = makeEl("div", "quick-meta");
      meta.appendChild(makeEl("span", "quick-name", r.name));
      const rpc = r.ipc_connected ? " + RPC" : "";
      meta.appendChild(makeEl("span", "quick-sub", `${r.exe}${rpc} · ${r.uptime}`));

      const btns = makeEl("div", "quick-btns");
      const stopBtn = makeEl("button", "btn-danger-sm", "Stop");
      stopBtn.type = "button";
      stopBtn.addEventListener("click", () => stopGame(r.key));
      btns.appendChild(stopBtn);

      li.append(meta, btns);
      ul.appendChild(li);
    }
  }

  function renderCatalog() {
    const tbody = $("catalog-tbody");
    if (!tbody) return;
    tbody.replaceChildren();
    $("catalog-count").textContent = `${appState.catalogGames.length} shown`;

    if (!appState.catalogGames.length) {
      const tr = makeEl("tr");
      const td = makeEl("td", "", "No matches. Try Search live or Add App ID.");
      td.colSpan = 5;
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }

    for (const g of appState.catalogGames) {
      const tr = makeEl("tr");

      const tdName = makeEl("td", "", g.name);
      tdName.title = g.name;
      tr.appendChild(tdName);

      const exeTxt = g.exe_path || g.exe;
      const tdExe = makeEl("td", "mono-cell", exeTxt);
      tdExe.title = exeTxt;
      tr.appendChild(tdExe);

      const tdType = makeEl("td");
      let badgeLabel = "Game";
      let badgeCls = "type-badge";
      if (g.running) {
        badgeLabel = `Running ${g.uptime}`;
        badgeCls = "type-badge is-running";
      } else if (g.roblox) {
        badgeLabel = "Roblox";
        badgeCls = "type-badge is-app";
      } else if (g.non_game) {
        badgeLabel = "App";
        badgeCls = "type-badge is-app";
      } else if (g.activity) {
        badgeLabel = "Activity";
        badgeCls = "type-badge is-app";
      } else if (g.is_quest) {
        badgeLabel = "Quest";
        badgeCls = "type-badge is-app";
      }
      tdType.appendChild(makeEl("span", badgeCls, badgeLabel));
      tr.appendChild(tdType);

      tr.appendChild(makeEl("td", "mono-cell", g.added_date || "-"));

      const tdAct = makeEl("td", "col-act");
      tdAct.appendChild(buildActionButton(g));
      tr.appendChild(tdAct);

      tbody.appendChild(tr);
    }
  }

  function renderRoblox() {
    const tbody = $("roblox-tbody");
    if (!tbody) return;
    tbody.replaceChildren();

    const list = appState.robloxGames || [];
    if (!list.length) {
      const tr = makeEl("tr");
      const td = makeEl("td", "", "No Roblox titles loaded");
      td.colSpan = 4;
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }

    for (const g of list) {
      const tr = makeEl("tr");
      const tdName = makeEl("td", "", g.name);
      tdName.title = g.name;
      tr.appendChild(tdName);

      const exeTxt = g.exe_path || g.exe;
      const tdExe = makeEl("td", "mono-cell", exeTxt);
      tdExe.title = exeTxt;
      tr.appendChild(tdExe);

      const stTd = makeEl("td");
      if (g.running) {
        const lbl = g.ipc_connected ? `Running ${g.uptime} + RPC` : `Running ${g.uptime}`;
        stTd.appendChild(makeEl("span", "type-badge is-running", lbl));
      } else {
        stTd.appendChild(makeEl("span", "type-badge is-app", "Roblox"));
      }
      tr.appendChild(stTd);

      const tdAct = makeEl("td", "col-act");
      tdAct.appendChild(buildActionButton(g));
      tr.appendChild(tdAct);
      tbody.appendChild(tr);
    }
  }

  function renderState() {
    const s = appState.stateData;
    if (!s) return;

    const counts = s.counts || {};
    $("stat-total").textContent = (counts.total || 0).toLocaleString();
    $("stat-total-note").textContent = `${counts.apps || 0} apps, ${counts.activities || 0} activities`;

    $("stat-roblox").textContent = String((counts.roblox || 0) + (counts.apps || 0));
    $("stat-roblox-note").textContent = `${counts.roblox || 0} Roblox, ${counts.apps || 0} apps`;

    $("stat-running").textContent = String(counts.running || 0);
    $("stat-running-note").textContent = counts.running
      ? s.running_games[0].name
      : "No active process";

    // Sync pill
    const syncState = s.sync_state || {};
    const syncDot = $("sync-dot");
    const syncText = $("sync-text");
    if (syncState.status === "syncing") {
      syncDot.classList.remove("is-ok");
      syncText.textContent = "Syncing";
    } else if (syncState.status === "done") {
      syncDot.classList.add("is-ok");
      syncText.textContent = `${(counts.total || 0).toLocaleString()} synced`;
    } else if (syncState.status === "error") {
      syncDot.classList.remove("is-ok");
      syncText.textContent = "Cached";
    } else {
      syncText.textContent = `${(counts.total || 0).toLocaleString()} loaded`;
    }

    if (appState.lastSyncStatus === "syncing" && syncState.status === "done") {
      loadOverviewLists();
      if (appState.view === "catalog") loadCatalog();
      if (appState.view === "roblox") loadRoblox();
    }
    appState.lastSyncStatus = syncState.status;

    // Discord Client status
    const dDot = $("sidebar-discord-dot");
    const dText = $("sidebar-discord-text");
    const dTag = $("discord-client-tag");
    if (s.discord_open) {
      dDot.classList.add("is-open");
      dText.textContent = "Discord open";
      dTag.textContent = "Discord Open";
      dTag.classList.add("is-open");
    } else {
      dDot.classList.remove("is-open");
      dText.textContent = "Discord closed";
      dTag.textContent = "Discord Closed";
      dTag.classList.remove("is-open");
    }

    // Running badges & stop buttons
    const runningCount = counts.running || 0;
    const navBadge = $("nav-running-badge");
    navBadge.textContent = String(runningCount);
    navBadge.hidden = runningCount === 0;
    $("btn-top-stop").hidden = runningCount === 0;
    $("btn-sidebar-stop").hidden = runningCount === 0;

    const first = s.running_games?.[0];
    $("sidebar-session-title").textContent = first ? `${first.name} (${first.uptime})` : "Idle";

    renderActiveList();
  }

  async function refreshState() {
    try {
      appState.stateData = await api("/api/state");
      renderState();
    } catch (_) {}
  }

  async function loadOverviewLists() {
    try {
      const [appsRes, robloxRes, latestRes] = await Promise.all([
        api("/api/games?filter=apps&limit=4"),
        api("/api/games?filter=roblox&limit=3"),
        api("/api/games?filter=latest&limit=5"),
      ]);

      const apps = appsRes.games || [];
      const rblx = robloxRes.games || [];
      const ff = apps.find((g) => g.name.toLowerCase() === "firefox");
      const ubg = rblx.find((g) => g.name.toLowerCase().includes("untitled boxing"));

      const merged = [];
      if (ff) merged.push(ff);
      if (ubg) merged.push(ubg);
      for (const item of [...apps, ...rblx]) {
        if (!merged.some((x) => x.key === item.key) && merged.length < 5) {
          merged.push(item);
        }
      }

      appState.quickApps = merged;
      appState.latestGames = latestRes.games || [];

      renderQuickList("quick-apps-list", appState.quickApps);
      renderQuickList("overview-latest-list", appState.latestGames);
    } catch (_) {}
  }

  async function loadCatalog() {
    try {
      const q = encodeURIComponent(appState.query);
      const data = await api(`/api/games?filter=${appState.filter}&q=${q}&limit=200`);
      appState.catalogGames = data.games || [];
      renderCatalog();
    } catch (e) {
      showToast(e.message);
    }
  }

  async function loadRoblox() {
    try {
      const data = await api("/api/games?filter=roblox&limit=100");
      appState.robloxGames = data.games || [];
      renderRoblox();
    } catch (e) {
      showToast(e.message);
    }
  }

  async function refreshCurrentViews() {
    await refreshState();
    await loadOverviewLists();
    if (appState.view === "catalog") await loadCatalog();
    if (appState.view === "roblox") await loadRoblox();
  }

  async function startGame(g) {
    try {
      const res = await api("/api/games/start", {
        method: "POST",
        body: JSON.stringify({
          app_id: g.id || "",
          name: g.name,
          exe: g.exe,
          exe_path: g.exe_path || g.exe,
          target_seconds: null,
          args: g.args || null,
          non_game: Boolean(g.non_game),
          roblox: Boolean(g.roblox),
          activity_details: g.activity_details || null,
          extra_exes: g.extra_exes || null,
          ipc_app_id: g.parent_app_id || null,
        }),
      });
      showToast(res.message || `Started ${g.name}`);
      await refreshCurrentViews();
    } catch (e) {
      showToast(e.message);
    }
  }

  async function startRobloxByName(name) {
    const clean = name.trim();
    if (!clean) {
      showToast("Enter a Roblox game name");
      return;
    }
    try {
      const res = await api("/api/roblox/start", {
        method: "POST",
        body: JSON.stringify({ name: clean }),
      });
      showToast(res.message || `Started ${clean}`);
      $("roblox-exp-input").value = "";
      await refreshCurrentViews();
    } catch (e) {
      showToast(e.message);
    }
  }

  async function stopGame(key) {
    await api("/api/games/stop", { method: "POST", body: JSON.stringify({ key }) });
    showToast("Process stopped");
    await refreshCurrentViews();
  }

  async function stopAllGames() {
    await api("/api/games/stop-all", { method: "POST" });
    showToast("All processes stopped");
    await refreshCurrentViews();
  }

  function setupEvents() {
    document.querySelectorAll("[data-view]").forEach((btn) => {
      btn.addEventListener("click", () => setView(btn.dataset.view));
    });

    document.querySelectorAll("[data-jump]").forEach((el) => {
      el.addEventListener("click", (e) => {
        if (e.target.closest("button") && !e.target.closest(".icon-circle")) return;
        const target = el.dataset.jump;
        if (target === "catalog-running") {
          setView("catalog");
          setFilter("running");
        } else {
          setView(target);
        }
      });
    });

    document.querySelectorAll("[data-theme-pick]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const theme = btn.dataset.themePick;
        applyTheme(theme);
        try {
          await api("/api/settings", {
            method: "POST",
            body: JSON.stringify({ theme }),
          });
        } catch (_) {}
      });
    });

    $("btn-top-stop").addEventListener("click", stopAllGames);
    $("btn-sidebar-stop").addEventListener("click", stopAllGames);

    $("btn-see-all-apps").addEventListener("click", () => {
      setView("catalog");
      setFilter("apps");
    });

    $("btn-see-latest").addEventListener("click", () => {
      setView("catalog");
      setFilter("latest");
    });

    document.querySelectorAll(".seg-btn[data-filter]").forEach((btn) => {
      btn.addEventListener("click", () => setFilter(btn.dataset.filter));
    });

    $("global-search").addEventListener("input", (e) => {
      appState.query = e.target.value;
      clearTimeout(searchDebounce);
      searchDebounce = setTimeout(() => {
        if (appState.view !== "catalog" && appState.query.trim()) {
          setView("catalog");
        } else {
          loadCatalog();
        }
      }, 150);
    });

    $("global-search-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      appState.query = $("global-search").value;
      setView("catalog");
      await loadCatalog();
    });

    $("btn-sync-now").addEventListener("click", async () => {
      const btn = $("btn-sync-now");
      btn.disabled = true;
      showToast("Syncing latest games from Discord...");
      try {
        const res = await api("/api/sync", { method: "POST" });
        showToast(res.message);
        await refreshCurrentViews();
      } catch (e) {
        showToast(e.message);
      } finally {
        btn.disabled = false;
      }
    });

    $("btn-search-live").addEventListener("click", async () => {
      const q = $("global-search").value.trim();
      if (!q) {
        showToast("Enter a game or app name first");
        return;
      }
      const btn = $("btn-search-live");
      btn.disabled = true;
      try {
        const res = await api("/api/search-live", {
          method: "POST",
          body: JSON.stringify({ query: q }),
        });
        showToast(`Found ${res.count} live match(es)`);
        await loadCatalog();
      } catch (e) {
        showToast(e.message);
      } finally {
        btn.disabled = false;
      }
    });

    $("btn-ubg-start").addEventListener("click", () => {
      startRobloxByName("Untitled Boxing Game");
    });

    $("roblox-custom-form").addEventListener("submit", (e) => {
      e.preventDefault();
      startRobloxByName($("roblox-exp-input").value);
    });

    const dialog = $("add-app-dialog");
    const openDialog = () => {
      $("add-app-input").value = "";
      dialog.showModal();
    };
    $("btn-open-add-modal").addEventListener("click", openDialog);
    $("btn-catalog-add").addEventListener("click", openDialog);
    $("btn-close-dialog").addEventListener("click", () => dialog.close());
    $("btn-cancel-dialog").addEventListener("click", () => dialog.close());

    if (!("closedBy" in HTMLDialogElement.prototype)) {
      let downOutside = false;
      const isOutside = (e) => {
        const r = dialog.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      dialog.addEventListener("pointerdown", (e) => {
        downOutside = isOutside(e);
      });
      dialog.addEventListener("pointerup", (e) => {
        if (downOutside && isOutside(e)) dialog.close();
      });
    }

    $("add-app-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const val = $("add-app-input").value.trim();
      if (!val) return;
      try {
        const res = await api("/api/add-app", {
          method: "POST",
          body: JSON.stringify({ input: val }),
        });
        dialog.close();
        if (res.game) {
          $("global-search").value = res.game.name;
          appState.query = res.game.name;
          setView("catalog");
          setFilter("all");
          showToast(`Added ${res.game.name}`);
        }
      } catch (err) {
        showToast(err.message);
      }
    });
  }

  async function init() {
    setupEvents();
    try {
      const settings = await api("/api/settings");
      if (settings.theme) applyTheme(settings.theme);
    } catch (_) {
      applyTheme("stone-heart");
    }

    await refreshState();
    await loadOverviewLists();

    setInterval(async () => {
      await refreshState();
      if (appState.view === "catalog" && appState.stateData?.counts?.running > 0) {
        await loadCatalog();
      }
      if (appState.view === "roblox" && appState.stateData?.counts?.running > 0) {
        await loadRoblox();
      }
    }, 1000);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
