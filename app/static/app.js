const state = {
  hosts: [],
  meta: { locations: [], device_types: [], tags: [], connection_types: [] },
  catalogs: { locations: [], device_type_groups: [], device_types: [] },
  controller: { url: "https://192.168.1.1", username: "", site: "", has_api_key: false, has_password: false, configured: false },
  discovery: { vendor: "", vendors: [], fields: {}, configured: false, name: "" },
  integrations: { categories: [], catalog: [], saved: [] },
  lastDiscover: null,
  groupBy: "location",
  statusFilter: "all",
  query: "",
  view: "dashboard",
  loginView: "dashboard",
  topology: { configured: false, error: "", nodes: [] },
  topologyLocations: null,
  topologyLocationMenuOpen: false,
  topologyDeviceTypes: null,
  topologyDeviceMenuOpen: false,
  topologyOrientation: "horizontal",
  topologyHideWireless: false,
  topologyExplodedId: null,
  configView: "locations",
  devicesView: "summary",
  expandedHosts: new Set(),
  expandedDeviceTypes: new Set(),
  collapsedConfigGroups: new Set(),
  collapsedConfigLocations: new Set(),
  collapsedConfigLocationTree: new Set(),
  addingSublocationParentId: null,
  addingSublocationFocus: false,
  editingLocations: false,
  editingDeviceTypeGroups: false,
  editingDeviceTypes: false,
  collapsedConfigDeviceTypes: new Set(),
  collapsedDashboardLocations: new Set(),
  collapsedDevicesLocations: new Set(),
  dashboardLayout: "list",
  dashboardMode: "detail",
  dashboardLocation: "",
  dashboardSplitScreen: false,
  highlightedDeviceId: null,
  discoverDhcpLoaded: false,
  discoverConfigureIndex: null,
  username: "",
  role: "admin",
  userId: null,
  savedViews: null,
  users: [],
  selectedUserId: null,
  refreshTimer: null,
  version: "",
  update: { update_available: false, current_version: "", latest_version: "", release_notes: {} },
};

const board = document.getElementById("host-board");
const dashboardList = document.getElementById("dashboard-list");
const configDeviceList = document.getElementById("config-device-list");
const dialog = document.getElementById("host-dialog");
const reassignDialog = document.getElementById("reassign-dialog");
const reassignForm = document.getElementById("reassign-form");
const discoverForm = document.getElementById("discover-form");
const apiKeysDialog = document.getElementById("api-keys-dialog");
const integrationForm = document.getElementById("integration-form");
const form = document.getElementById("host-form");
const methodsList = document.getElementById("methods-list");
const configForm = document.getElementById("config-form");
const configMethodsList = document.getElementById("config-methods-list");
const toastEl = document.getElementById("toast");
const BAR_SEGMENTS = 24;

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function showToast(message) {
  toastEl.hidden = false;
  toastEl.textContent = message;
  window.clearTimeout(showToast.timer);
  showToast.timer = window.setTimeout(() => {
    toastEl.hidden = true;
  }, 2200);
}

function discoverProgressLabel(source, seconds) {
  const sourceName =
    source === "local"
      ? "the local network"
      : document.getElementById("discover-source")?.selectedOptions?.[0]?.textContent || "the selected source";
  return `Fetching from ${sourceName}… ${seconds}s. Still working.`;
}

function startDiscoverProgress(source) {
  const box = document.getElementById("discover-progress");
  const text = document.getElementById("discover-progress-text");
  if (!box || !text) return;
  const started = Date.now();
  box.hidden = false;
  text.textContent = discoverProgressLabel(source, 0);
  window.clearInterval(startDiscoverProgress.timer);
  startDiscoverProgress.timer = window.setInterval(() => {
    const seconds = Math.max(1, Math.round((Date.now() - started) / 1000));
    text.textContent = discoverProgressLabel(source, seconds);
  }, 1000);
}

function stopDiscoverProgress() {
  window.clearInterval(startDiscoverProgress.timer);
  const box = document.getElementById("discover-progress");
  if (box) box.hidden = true;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (response.status === 204) {
    return null;
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    const message = Array.isArray(detail)
      ? detail.map((item) => item.msg || JSON.stringify(item)).join("; ")
      : detail && typeof detail === "object"
        ? detail.message || "Request failed"
        : detail || "Request failed";
    const error = new Error(message);
    error.status = response.status;
    error.detail = detail;
    if (response.status === 401 && !path.startsWith("/api/auth/")) {
      showLoggedOut();
    }
    throw error;
  }
  return data;
}

function setAuthError(id, message) {
  const errorEl = document.getElementById(id);
  if (!errorEl) return;
  errorEl.hidden = !message;
  errorEl.textContent = message || "";
}

function showAuthCard(id) {
  ["setup-form", "login-form", "forgot-form", "recovery-card"].forEach((cardId) => {
    const card = document.getElementById(cardId);
    if (card) card.hidden = cardId !== id;
  });
}

function showLoggedOut(setupRequired = false) {
  document.body.classList.add("logged-out");
  document.body.classList.remove("role-view", "role-admin", "view-dashboard", "view-devices", "view-config", "view-topology", "dashboard-split-screen");
  state.username = "";
  state.role = "admin";
  state.userId = null;
  document.getElementById("signed-in-user").textContent = "";
  if (state.refreshTimer) {
    window.clearInterval(state.refreshTimer);
    state.refreshTimer = null;
  }
  showAuthCard(setupRequired ? "setup-form" : "login-form");
}

function showRecoveryCode(code) {
  document.getElementById("recovery-code-value").textContent = code;
  document.body.classList.add("logged-out");
  showAuthCard("recovery-card");
}

function isAdmin() {
  return state.role === "admin";
}

const SCREEN_VIEW_KEYS = ["dashboard", "topology", "devices", "config"];
const SCREEN_VIEW_LABELS = {
  dashboard: "Dashboard",
  topology: "Topology",
  devices: "Devices",
  config: "Config",
};

function currentScreenName() {
  return SCREEN_VIEW_KEYS.includes(state.view) ? state.view : "dashboard";
}

function emptyScreenViews() {
  return { defaultView: "", views: [] };
}

function emptySavedViews() {
  return {
    version: 2,
    defaultScreen: "dashboard",
    screens: {
      dashboard: emptyScreenViews(),
      topology: emptyScreenViews(),
      devices: emptyScreenViews(),
      config: emptyScreenViews(),
    },
  };
}

function isNamedViewConfig(config) {
  return Boolean(config && config.screens && typeof config.screens === "object");
}

function isLegacyViewConfig(config) {
  return Boolean(config) && !isNamedViewConfig(config) && Object.keys(config).length > 0;
}

function currentScreenConfig(screen = currentScreenName()) {
  if (screen === "dashboard") {
    return {
      dashboardLayout: state.dashboardLayout,
      dashboardMode: state.dashboardMode,
      dashboardLocation: state.dashboardLocation,
      dashboardSplitScreen: state.dashboardSplitScreen,
      collapsedDashboardLocations: [...state.collapsedDashboardLocations],
      expandedHosts: [...state.expandedHosts],
    };
  }
  if (screen === "topology") {
    return {
      topologyLocations: state.topologyLocations ? [...state.topologyLocations] : null,
      topologyDeviceTypes: state.topologyDeviceTypes ? [...state.topologyDeviceTypes] : null,
      topologyOrientation: state.topologyOrientation === "vertical" ? "vertical" : "horizontal",
    };
  }
  if (screen === "devices") {
    return {
      devicesView: state.devicesView,
      groupBy: state.groupBy,
      statusFilter: state.statusFilter,
      query: state.query,
      collapsedDevicesLocations: [...state.collapsedDevicesLocations],
      expandedDeviceTypes: [...state.expandedDeviceTypes],
    };
  }
  return {
    configView: state.configView,
    collapsedConfigGroups: [...state.collapsedConfigGroups],
    collapsedConfigLocations: [...state.collapsedConfigLocations],
    collapsedConfigDeviceTypes: [...state.collapsedConfigDeviceTypes],
  };
}

function applyScreenConfig(screen, config) {
  const saved = config || {};
  if (screen === "dashboard") {
    state.dashboardLayout = saved.dashboardLayout || "list";
    state.dashboardMode = saved.dashboardMode || "detail";
    state.dashboardLocation = saved.dashboardLocation || "";
    state.dashboardSplitScreen = Boolean(saved.dashboardSplitScreen);
    state.collapsedDashboardLocations = new Set(saved.collapsedDashboardLocations || []);
    state.expandedHosts = new Set((saved.expandedHosts || []).map((id) => Number(id)));
    return;
  }
  if (screen === "topology") {
    state.topologyLocations = Array.isArray(saved.topologyLocations) ? new Set(saved.topologyLocations) : null;
    state.topologyDeviceTypes = Array.isArray(saved.topologyDeviceTypes) ? new Set(saved.topologyDeviceTypes) : null;
    state.topologyOrientation = saved.topologyOrientation === "vertical" ? "vertical" : "horizontal";
    return;
  }
  if (screen === "devices") {
    state.devicesView = saved.devicesView || "summary";
    state.groupBy = saved.groupBy || "location";
    state.statusFilter = saved.statusFilter || "all";
    state.query = saved.query || "";
    state.collapsedDevicesLocations = new Set(saved.collapsedDevicesLocations || []);
    state.expandedDeviceTypes = new Set(saved.expandedDeviceTypes || []);
    const groupBy = document.getElementById("group-by");
    const statusFilter = document.getElementById("status-filter");
    const searchInput = document.getElementById("search-input");
    if (groupBy) groupBy.value = state.groupBy;
    if (statusFilter) statusFilter.value = state.statusFilter;
    if (searchInput) searchInput.value = state.query;
    return;
  }
  if (isAdmin() && saved.configView) {
    state.configView = saved.configView;
  }
  state.collapsedConfigGroups = new Set(saved.collapsedConfigGroups || []);
  state.collapsedConfigLocations = new Set(saved.collapsedConfigLocations || []);
  state.collapsedConfigDeviceTypes = new Set(saved.collapsedConfigDeviceTypes || []);
}

function currentViewConfig() {
  return {
    view: state.view === "config" ? state.loginView || "dashboard" : state.view,
    ...currentScreenConfig("dashboard"),
    ...currentScreenConfig("topology"),
    ...currentScreenConfig("devices"),
    ...currentScreenConfig("config"),
  };
}

function applyViewConfig(config) {
  const saved = config || {};
  applyScreenConfig("dashboard", saved);
  applyScreenConfig("topology", saved);
  applyScreenConfig("devices", saved);
  applyScreenConfig("config", saved);
  const savedView = saved.view === "config" ? "dashboard" : saved.view || "dashboard";
  const nextView = !isAdmin() && savedView === "devices" ? "dashboard" : savedView;
  setView(nextView);
}

function normalizeScreenViews(screenState) {
  const views = Array.isArray(screenState?.views)
    ? screenState.views
        .map((item) => ({
          name: String(item?.name || "").trim().slice(0, 80),
          config: item?.config && typeof item.config === "object" ? item.config : {},
        }))
        .filter((item) => item.name)
    : [];
  const names = new Set(views.map((item) => item.name.toLowerCase()));
  const defaultView = String(screenState?.defaultView || "").trim();
  return {
    defaultView: names.has(defaultView.toLowerCase()) ? views.find((item) => item.name.toLowerCase() === defaultView.toLowerCase()).name : "",
    views,
  };
}

function migrateLegacyViewConfig(legacy) {
  const next = emptySavedViews();
  const savedView = legacy.view === "config" ? "dashboard" : legacy.view || "dashboard";
  next.defaultScreen = SCREEN_VIEW_KEYS.includes(savedView) ? savedView : "dashboard";
  SCREEN_VIEW_KEYS.forEach((screen) => {
    next.screens[screen] = {
      defaultView: "Saved view",
      views: [{ name: "Saved view", config: currentScreenConfigFromLegacy(screen, legacy) }],
    };
  });
  return next;
}

function currentScreenConfigFromLegacy(screen, legacy) {
  if (screen === "dashboard") {
    return {
      dashboardLayout: legacy.dashboardLayout || "list",
      dashboardMode: legacy.dashboardMode || "detail",
      dashboardLocation: legacy.dashboardLocation || "",
      dashboardSplitScreen: Boolean(legacy.dashboardSplitScreen),
      collapsedDashboardLocations: legacy.collapsedDashboardLocations || [],
      expandedHosts: legacy.expandedHosts || [],
    };
  }
  if (screen === "topology") {
    return {
      topologyLocations: Array.isArray(legacy.topologyLocations) ? legacy.topologyLocations : null,
      topologyDeviceTypes: Array.isArray(legacy.topologyDeviceTypes) ? legacy.topologyDeviceTypes : null,
      topologyOrientation: legacy.topologyOrientation === "vertical" ? "vertical" : "horizontal",
    };
  }
  if (screen === "devices") {
    return {
      devicesView: legacy.devicesView || "summary",
      groupBy: legacy.groupBy || "location",
      statusFilter: legacy.statusFilter || "all",
      query: legacy.query || "",
      collapsedDevicesLocations: legacy.collapsedDevicesLocations || [],
      expandedDeviceTypes: legacy.expandedDeviceTypes || [],
    };
  }
  return {
    configView: legacy.configView || "locations",
    collapsedConfigGroups: legacy.collapsedConfigGroups || [],
    collapsedConfigLocations: legacy.collapsedConfigLocations || [],
    collapsedConfigDeviceTypes: legacy.collapsedConfigDeviceTypes || [],
  };
}

function savedViewsFromConfig(config) {
  if (isNamedViewConfig(config)) {
    const next = emptySavedViews();
    const defaultScreen = String(config.defaultScreen || "dashboard");
    next.defaultScreen = SCREEN_VIEW_KEYS.includes(defaultScreen) ? defaultScreen : "dashboard";
    SCREEN_VIEW_KEYS.forEach((screen) => {
      next.screens[screen] = normalizeScreenViews(config.screens[screen]);
    });
    return next;
  }
  if (isLegacyViewConfig(config)) return migrateLegacyViewConfig(config);
  return emptySavedViews();
}

function findSavedView(screen, name) {
  const wanted = String(name || "").trim().toLowerCase();
  return (state.savedViews?.screens?.[screen]?.views || []).find((item) => item.name.toLowerCase() === wanted) || null;
}

function applyDefaultScreenViews() {
  SCREEN_VIEW_KEYS.forEach((screen) => {
    const screenState = state.savedViews?.screens?.[screen];
    const saved = findSavedView(screen, screenState?.defaultView);
    if (saved) applyScreenConfig(screen, saved.config);
  });
}

function nextDefaultScreen() {
  const savedView = state.savedViews?.defaultScreen || "dashboard";
  if (!isAdmin() && savedView === "devices") return "dashboard";
  return SCREEN_VIEW_KEYS.includes(savedView) ? savedView : "dashboard";
}

function applySavedViewConfig(config) {
  state.savedViews = savedViewsFromConfig(config);
  if (isNamedViewConfig(config) || isLegacyViewConfig(config)) {
    if (isNamedViewConfig(config)) {
      applyDefaultScreenViews();
      const nextView = nextDefaultScreen();
      setView(nextView);
      if (nextView !== "dashboard") {
        const dashboardDefault = findSavedView("dashboard", state.savedViews.screens.dashboard.defaultView);
        if (dashboardDefault) applyScreenConfig("dashboard", dashboardDefault.config);
      }
      return;
    }
    applyViewConfig(config);
    return;
  }
  setView("dashboard");
}

async function persistSavedViews() {
  await api("/api/auth/view", {
    method: "PUT",
    body: JSON.stringify({ view_config: state.savedViews }),
  });
}

function renderSaveViewList() {
  const list = document.getElementById("save-view-list");
  if (!list) return;
  const screen = currentScreenName();
  const screenState = state.savedViews?.screens?.[screen] || emptyScreenViews();
  if (!screenState.views.length) {
    list.innerHTML = `<p class="muted">No saved views for ${SCREEN_VIEW_LABELS[screen]} yet.</p>`;
    return;
  }
  list.innerHTML = screenState.views
    .map((item) => {
      const isDefault = item.name === screenState.defaultView;
      return `<div class="save-view-item">
        <div>
          <strong>${escapeHtml(item.name)}</strong>
          ${isDefault ? '<div class="muted">Default view</div>' : ""}
        </div>
        <div class="save-view-item-actions">
          <button type="button" class="btn ghost" data-save-view-apply="${escapeHtml(item.name)}">Apply</button>
          <button type="button" class="btn ghost" data-save-view-default="${escapeHtml(item.name)}" ${isDefault ? "disabled" : ""}>Set default</button>
          <button type="button" class="btn ghost" data-save-view-delete="${escapeHtml(item.name)}">Delete</button>
        </div>
      </div>`;
    })
    .join("");
}

function openSaveViewDialog() {
  if (!state.savedViews) state.savedViews = emptySavedViews();
  const screen = currentScreenName();
  const dialog = document.getElementById("save-view-dialog");
  document.getElementById("save-view-title").textContent = `Save ${SCREEN_VIEW_LABELS[screen]} view`;
  document.getElementById("save-view-copy").textContent = `Save the current ${SCREEN_VIEW_LABELS[screen]} choices as a named view. You can keep more than one view and choose a default for this screen.`;
  document.getElementById("save-view-name").value = "";
  document.getElementById("save-view-default").checked = false;
  setAuthError("save-view-error", "");
  renderSaveViewList();
  if (!dialog.open) dialog.showModal();
  document.getElementById("save-view-name").focus();
}

function closeSaveViewDialog() {
  const dialog = document.getElementById("save-view-dialog");
  if (dialog?.open) dialog.close();
}

async function saveNamedView() {
  const screen = currentScreenName();
  const name = document.getElementById("save-view-name").value.trim();
  const makeDefault = document.getElementById("save-view-default").checked;
  if (!name) {
    setAuthError("save-view-error", "Enter a view name");
    return;
  }
  if (!state.savedViews) state.savedViews = emptySavedViews();
  const screenState = state.savedViews.screens[screen];
  const existing = findSavedView(screen, name);
  if (!existing && screenState.views.length >= 20) {
    setAuthError("save-view-error", "This screen already has 20 saved views");
    return;
  }
  const config = currentScreenConfig(screen);
  if (existing) {
    existing.name = name;
    existing.config = config;
  } else {
    screenState.views.push({ name, config });
  }
  if (makeDefault) {
    screenState.defaultView = name;
    state.savedViews.defaultScreen = screen;
  }
  try {
    await persistSavedViews();
    renderSaveViewList();
    document.getElementById("save-view-name").value = "";
    document.getElementById("save-view-default").checked = false;
    setAuthError("save-view-error", "");
    showToast(makeDefault ? `Saved ${name} as the default ${SCREEN_VIEW_LABELS[screen]} view` : `Saved ${name}`);
  } catch (error) {
    setAuthError("save-view-error", error.message);
  }
}

async function applyNamedView(name) {
  const screen = currentScreenName();
  const saved = findSavedView(screen, name);
  if (!saved) return;
  applyScreenConfig(screen, saved.config);
  if (screen === "config") setConfigView(state.configView);
  setView(screen);
  await refresh();
  closeSaveViewDialog();
  showToast(`Applied ${saved.name}`);
}

async function setDefaultNamedView(name) {
  const screen = currentScreenName();
  const saved = findSavedView(screen, name);
  if (!saved || !state.savedViews) return;
  state.savedViews.screens[screen].defaultView = saved.name;
  state.savedViews.defaultScreen = screen;
  try {
    await persistSavedViews();
    applyScreenConfig(screen, saved.config);
    if (screen === "config") setConfigView(state.configView);
    setView(screen);
    await refresh();
    renderSaveViewList();
    showToast(`${saved.name} is the default ${SCREEN_VIEW_LABELS[screen]} view`);
  } catch (error) {
    setAuthError("save-view-error", error.message);
  }
}

async function deleteNamedView(name) {
  const screen = currentScreenName();
  if (!state.savedViews) return;
  const screenState = state.savedViews.screens[screen];
  screenState.views = screenState.views.filter((item) => item.name.toLowerCase() !== String(name).trim().toLowerCase());
  if (screenState.defaultView.toLowerCase() === String(name).trim().toLowerCase()) {
    screenState.defaultView = "";
  }
  try {
    await persistSavedViews();
    renderSaveViewList();
    showToast(`Deleted ${name}`);
  } catch (error) {
    setAuthError("save-view-error", error.message);
  }
}

function applyRoleChrome() {
  document.body.classList.toggle("role-view", !isAdmin());
  document.body.classList.toggle("role-admin", isAdmin());
  const checkAll = document.getElementById("check-all-btn");
  if (checkAll) checkAll.hidden = !isAdmin();
  const intro = document.getElementById("config-intro");
  if (intro) {
    intro.textContent = isAdmin()
      ? "Build location and grouped device type options first, then add devices. Save API connections under Integrations. Press Save view to keep named choices for the current screen."
      : "Change the dashboard layout while you use the app, then press Save view to keep named choices for the current screen.";
  }
  if (!isAdmin() && state.view === "devices") {
    setView("dashboard");
  }
}

async function enterApp(username) {
  const me = await api("/api/auth/me");
  state.username = me.username || username || "";
  state.role = me.role || "admin";
  state.userId = me.id;
  document.getElementById("signed-in-user").textContent = `User: ${state.username}`;
  document.body.classList.remove("logged-out");
  ["setup-form", "login-form", "forgot-form", "recovery-card"].forEach((cardId) => {
    const card = document.getElementById(cardId);
    if (card) card.hidden = true;
  });
  applyRoleChrome();
  await refreshUpdateStatus();
  applySavedViewConfig(me.view_config || {});
  await refresh();
  startBackgroundIconPoll();
  if (!state.refreshTimer) {
    state.refreshTimer = window.setInterval(() => {
      if (dragSession || document.body.classList.contains("logged-out")) return;
      refresh().catch(() => {});
    }, 5000);
  }
}

async function boot() {
  try {
    const status = await api("/api/auth/status");
    if (status.authenticated) {
      await enterApp(status.username);
      return;
    }
    showLoggedOut(status.setup_required);
  } catch (error) {
    showLoggedOut(false);
    setAuthError("login-error", error.message);
  }
}

function passwordsMatch(password, confirm, errorId) {
  if (password !== confirm) {
    setAuthError(errorId, "Passwords do not match");
    return false;
  }
  return true;
}

function selectedUser() {
  return state.users.find((user) => user.id === state.selectedUserId) || null;
}

function clearCreateUserRecovery() {
  const recoveryEl = document.getElementById("create-user-recovery");
  if (!recoveryEl) return;
  recoveryEl.hidden = true;
  recoveryEl.textContent = "";
}

function syncPasswordForm() {
  const user = selectedUser();
  const label = document.getElementById("change-password-user");
  const button = document.getElementById("change-password-btn");
  const deleteButton = document.getElementById("delete-user-btn");
  if (label) {
    label.textContent = user ? `Changing password for ${user.username}` : "Select a user first.";
  }
  if (button) button.disabled = !user;
  if (deleteButton) deleteButton.disabled = !user;
}

async function loadUsers() {
  state.users = await api("/api/users");
  if (state.selectedUserId && !state.users.some((user) => user.id === state.selectedUserId)) {
    state.selectedUserId = null;
  }
  const list = document.getElementById("user-list");
  if (!list) return;
  list.innerHTML = state.users
    .map(
      (user) => `
        <div class="user-row${user.id === state.selectedUserId ? " selected" : ""}" data-user-id="${user.id}">
          <label>
            <input type="radio" name="selected-user" value="${user.id}" ${user.id === state.selectedUserId ? "checked" : ""} />
            <strong>${escapeHtml(user.username)}</strong>
          </label>
          <span class="muted">${user.role === "admin" ? "Admin" : "View only"}</span>
        </div>
      `
    )
    .join("");
  syncPasswordForm();
}

function connectionHref(method) {
  const type = (method.type || "").toLowerCase();
  const target = (method.target || "").trim();
  if (!target) return null;
  if (/^[a-z][a-z0-9+.-]*:/i.test(target)) return target;
  if (type === "https" || type === "proxmox") return `https://${target}`;
  if (type === "http") return `http://${target}`;
  if (type === "ssh") return `ssh://${target}`;
  if (type === "rdp") return `rdp://${target}`;
  if (type === "vnc") return `vnc://${target}`;
  if (type === "smb") return `smb://${target}`;
  return target;
}

function isOpenable(href) {
  return /^(https?|ssh|rdp|vnc|smb):/i.test(href);
}

async function copyText(value) {
  try {
    await navigator.clipboard.writeText(value);
    showToast("Copied to clipboard");
  } catch {
    showToast("Copy failed");
  }
}

function filteredHosts() {
  const query = state.query.trim().toLowerCase();
  return state.hosts.filter((host) => {
    if (state.statusFilter !== "all" && host.last_status !== state.statusFilter) {
      return false;
    }
    if (!query) return true;
    const haystack = [
      host.name,
      host.location,
      host.device_type,
      host.model,
      host.ip_or_hostname,
      ...(host.tags || []),
    ]
      .join(" ")
      .toLowerCase();
    return haystack.includes(query);
  });
}

function deviceGroupFor(host) {
  const match = (state.catalogs.device_types || []).find((item) => item.name === host.device_type);
  return match?.group_name || "Ungrouped";
}

function groupedHosts(hosts) {
  if (state.groupBy === "none") {
    return [["All hosts", hosts]];
  }
  const groups = new Map();
  for (const host of hosts) {
    const key =
      state.groupBy === "device_group"
        ? deviceGroupFor(host)
        : host[state.groupBy] || "Unassigned";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(host);
  }
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
}

function formatChecked(host) {
  if (!host.last_checked_at) return "Not checked yet";
  const latency =
    host.last_latency_ms == null ? "" : ` · ${Math.round(host.last_latency_ms)} ms`;
  return `${host.last_status}${latency}`;
}

function formatLastChecked(value) {
  if (!value) return "Never checked";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

function uptimePercent(checks) {
  if (!checks.length) return null;
  const up = checks.filter((item) => item.status === "up").length;
  return Math.round((up / checks.length) * 100);
}

function uptimeBar(checks, label) {
  const samples = [...(checks || [])];
  while (samples.length < BAR_SEGMENTS) {
    samples.unshift({ status: "unknown" });
  }
  return samples
    .slice(-BAR_SEGMENTS)
    .map((item) => {
      const status = item.status || "unknown";
      const title = item.checked_at
        ? `${label} · ${status} · ${formatLastChecked(item.checked_at)}`
        : `${label} · No sample yet`;
      return `<span class="uptime-seg ${escapeHtml(status)}" title="${escapeHtml(title)}"></span>`;
    })
    .join("");
}

function methodLabel(method) {
  return method.label || method.type || "method";
}

function dashboardExpandable(host) {
  return (host.method_checks || host.connection_methods || []).length > 0;
}

function dashboardHostExpanded(host) {
  return state.dashboardMode === "expanded" || state.expandedHosts.has(host.id);
}

function locationHealth(hosts) {
  if (hosts.some((host) => host.last_status === "down")) return "down";
  if (hosts.some((host) => host.last_status === "degraded")) return "degraded";
  if (hosts.some((host) => host.last_status === "up")) return "up";
  return "unknown";
}

function locationCounts(hosts) {
  const counts = { up: 0, degraded: 0, down: 0, unknown: 0 };
  for (const host of hosts) {
    const status = host.last_status || "unknown";
    counts[status] = (counts[status] || 0) + 1;
  }
  return counts;
}

function locationCountLabel(hosts) {
  const counts = locationCounts(hosts);
  const parts = [];
  if (counts.up) parts.push(`${counts.up} up`);
  if (counts.degraded) parts.push(`${counts.degraded} warning`);
  if (counts.down) parts.push(`${counts.down} down`);
  if (counts.unknown) parts.push(`${counts.unknown} unknown`);
  return parts.join(" · ") || "No status";
}

function selectedDashboardLocation(groups) {
  if (state.dashboardLocation && groups.some(([location]) => location === state.dashboardLocation)) {
    return state.dashboardLocation;
  }
  const problem = groups.find(([, hosts]) => dashboardProblemHosts(hosts).length);
  return (problem || groups[0] || [""])[0];
}

function syncDashboardControls() {
  document.querySelectorAll("[data-dashboard-layout]").forEach((button) => {
    button.classList.toggle("active", button.dataset.dashboardLayout === state.dashboardLayout);
  });
  document.querySelectorAll("[data-dashboard-mode]").forEach((button) => {
    button.classList.toggle("active", button.dataset.dashboardMode === state.dashboardMode);
  });
}

function syncDashboardExpandButton() {
  const button = document.getElementById("dashboard-expand-btn");
  if (!button) return;
  const expandable = state.hosts.filter(dashboardExpandable);
  button.textContent = state.dashboardMode === "expanded" ? "Collapse all" : "Expand all";
  button.disabled = expandable.length === 0;
  syncDashboardControls();
}

function openDashboardDevice(hostId) {
  const host = state.hosts.find((item) => item.id === hostId);
  if (!host) return;
  if (!isAdmin()) {
    showToast("Devices is available to Admin accounts");
    return;
  }
  if (!filteredHosts().some((item) => item.id === hostId)) {
    state.query = "";
    state.statusFilter = "all";
    const searchInput = document.getElementById("search-input");
    const statusFilter = document.getElementById("status-filter");
    if (searchInput) searchInput.value = "";
    if (statusFilter) statusFilter.value = "all";
  }
  state.devicesView = "detail";
  state.highlightedDeviceId = hostId;
  expandDevicesLocationPath(host.location || "Unassigned");
  state.expandedDeviceTypes.add(deviceTypeKey(host.location || "Unassigned", host.device_type || "Unassigned"));
  setView("devices");
  const card = document.querySelector(`[data-device-id="${hostId}"]`);
  if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });
}

function syncStickyOffset() {
  const topbar = document.querySelector(".topbar");
  const height = topbar ? Math.ceil(topbar.getBoundingClientRect().height) : 0;
  document.documentElement.style.setProperty("--sticky-topbar-height", `${height}px`);
}

function topologyPaneVisible() {
  return state.view === "topology" || (state.view === "dashboard" && state.dashboardSplitScreen);
}

function syncSplitScreenButton() {
  const button = document.getElementById("dashboard-split-screen-btn");
  if (!button) return;
  const active = state.view === "dashboard" && state.dashboardSplitScreen;
  button.classList.toggle("active", active);
  button.setAttribute("aria-pressed", active ? "true" : "false");
}

function loadTopology() {
  return api("/api/topology")
    .then((topology) => {
      state.topology = topology;
      renderTopology();
    })
    .catch((error) => {
      state.topology = { configured: false, error: error.message, nodes: [] };
      renderTopology();
    });
}

function setView(view) {
  if (!isAdmin() && view === "devices") {
    view = "dashboard";
  }
  if (view !== "dashboard") {
    state.dashboardSplitScreen = false;
  }
  state.view = view;
  if (view === "dashboard" || view === "devices" || view === "topology") {
    state.loginView = view;
  }
  document.querySelectorAll(".menu-btn[data-view]").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === view);
  });
  const splitScreen = view === "dashboard" && state.dashboardSplitScreen;
  document.getElementById("view-dashboard").hidden = view !== "dashboard";
  const dashboardToolbar = document.getElementById("dashboard-toolbar");
  if (dashboardToolbar) dashboardToolbar.hidden = view !== "dashboard";
  document.getElementById("view-devices").hidden = view !== "devices";
  document.getElementById("view-config").hidden = view !== "config";
  const topologyView = document.getElementById("view-topology");
  if (topologyView) topologyView.hidden = !(view === "topology" || splitScreen);
  if (!topologyPaneVisible()) {
    state.topologyLocationMenuOpen = false;
    state.topologyDeviceMenuOpen = false;
    closeTopologyExplode();
  }
  document.body.classList.toggle("view-dashboard", view === "dashboard");
  document.body.classList.toggle("view-devices", view === "devices");
  document.body.classList.toggle("view-config", view === "config");
  document.body.classList.toggle("view-topology", view === "topology" || splitScreen);
  document.body.classList.toggle("dashboard-split-screen", splitScreen);
  syncSplitScreenButton();
  const topbarConfig = document.getElementById("topbar-config");
  if (topbarConfig) topbarConfig.hidden = view !== "config";
  const topbarUptime = document.getElementById("topbar-uptime");
  if (topbarUptime) topbarUptime.hidden = view !== "dashboard";
  const appVersion = document.getElementById("app-version");
  if (appVersion) appVersion.hidden = view !== "dashboard" || !state.version;
  const updateNotice = document.getElementById("dashboard-update-notice");
  if (updateNotice) {
    updateNotice.hidden = view !== "dashboard" || !state.update.update_available;
  }
  const configSubmenu = document.getElementById("config-submenu");
  if (configSubmenu) configSubmenu.hidden = view !== "config";
  syncStickyOffset();
  window.requestAnimationFrame(syncStickyOffset);
  if (view !== "devices") state.highlightedDeviceId = null;
  if (view !== "config") {
    clearCreateUserRecovery();
  }
  if (view === "config") {
    setConfigView(state.configView);
  }
  if (topologyPaneVisible()) {
    loadTopology();
  }
  render();
}

function dashboardLocationGroups(hosts) {
  const groups = new Map();
  for (const host of hosts) {
    const location = host.location || "Unassigned";
    if (!groups.has(location)) groups.set(location, []);
    groups.get(location).push(host);
  }
  const locationOrder = (state.catalogs.locations || []).map((item) => locationKey(item));
  return [...groups.entries()].sort(([a], [b]) => {
    const left = locationOrder.indexOf(a);
    const right = locationOrder.indexOf(b);
    return (left === -1 ? 999 : left) - (right === -1 ? 999 : right);
  });
}

function renderDashboardHost(host) {
  const percent = uptimePercent(host.recent_checks || []);
  const percentLabel = percent == null ? "n/a" : `${percent}%`;
  const methods = host.method_checks || [];
  const expanded = dashboardHostExpanded(host);
  const toggle = dashboardExpandable(host)
    ? `<button type="button" class="uptime-toggle" data-dashboard-toggle="${host.id}" aria-expanded="${expanded}" aria-label="${expanded ? "Collapse" : "Expand"} ${escapeHtml(host.name)} connection methods">${expanded ? "▾" : "▸"}</button>`
    : "";
  const methodRows = expanded
    ? `<div class="uptime-method-list">${methods
        .map((method) => {
          const methodPercent = uptimePercent(method.recent_checks || []);
          const methodPercentLabel = methodPercent == null ? "n/a" : `${methodPercent}%`;
          const label = methodLabel(method);
          return `
            <div class="uptime-method-row ${escapeHtml(method.last_status || "unknown")}">
              <div class="uptime-method-meta">
                <strong>${escapeHtml(label)}</strong>
                <span class="muted">${escapeHtml(methodPercentLabel)}</span>
              </div>
              <div class="uptime-bar" aria-label="${escapeHtml(host.name)} ${escapeHtml(label)} uptime history">${uptimeBar(method.recent_checks, label)}</div>
              <div class="uptime-checked">${escapeHtml(formatLastChecked(method.last_checked_at))}</div>
            </div>
          `;
        })
        .join("")}</div>`
    : "";
  const summaryMeta = expanded ? "" : `<span class="muted">${escapeHtml(percentLabel)}</span>`;
  const summaryBar = expanded
    ? ""
    : `<div class="uptime-bar" aria-label="${escapeHtml(host.name)} summary uptime history">${uptimeBar(host.recent_checks, `${host.name} summary`)}</div>`;
  const summaryChecked = expanded
    ? ""
    : `<div class="uptime-checked">${escapeHtml(formatLastChecked(host.last_checked_at))}</div>`;
  return `
    <article class="uptime-card ${escapeHtml(host.last_status || "unknown")}${expanded ? " expanded" : ""}" data-dashboard-host="${host.id}">
      <div class="uptime-row${expanded ? " expanded" : ""}">
        <div class="uptime-name">
          <div class="uptime-name-row">
            ${toggle}
            <strong>${escapeHtml(host.name)}</strong>
            ${summaryMeta}
          </div>
        </div>
        ${summaryBar}
        ${summaryChecked}
      </div>
      ${methodRows}
    </article>
  `;
}

function dashboardProblemHosts(hosts) {
  return hosts.filter((host) => host.last_status === "down" || host.last_status === "degraded");
}

function renderDashboardLocationHeader(location, hosts, collapsed) {
  const problems = dashboardProblemHosts(hosts);
  const problemNames = problems.map((host) => host.name).join(", ");
  return `
    <h3>
      <button type="button" class="catalog-collapse" data-collapse-dashboard-location="${escapeHtml(location)}" aria-expanded="${collapsed ? "false" : "true"}" aria-label="${collapsed ? "Expand" : "Collapse"} ${escapeHtml(dashboardLocationLabel(location))}">${collapsed ? "▸" : "▾"}</button>
      <span>${escapeHtml(dashboardLocationLabel(location))} (${hosts.length})</span>
      ${problemNames ? `<span class="uptime-location-problems">${escapeHtml(problemNames)}</span>` : ""}
    </h3>
  `;
}

function renderDashboardLocationList(location, hosts) {
  const collapsed = state.dashboardMode === "collapsed" || state.collapsedDashboardLocations.has(location);
  const problems = dashboardProblemHosts(hosts);
  return `
    <section class="uptime-location${collapsed ? " collapsed" : ""}${problems.length ? " has-problem" : ""}">
      ${renderDashboardLocationHeader(location, hosts, collapsed)}
      <div class="uptime-location-devices"${collapsed ? " hidden" : ""}>${hosts.map(renderDashboardHost).join("")}</div>
    </section>
  `;
}

function renderDashboardLocationCard(location, hosts, { selectable = false, compact = false } = {}) {
  const problems = dashboardProblemHosts(hosts);
  const problemNames = problems.map((host) => host.name).join(", ");
  const health = locationHealth(hosts);
  const selected = state.dashboardLocation === location;
  const cardsLayout = state.dashboardLayout === "cards";
  const showDevices = !compact && state.dashboardMode !== "collapsed";
  const problemClass = !cardsLayout && problems.length ? " has-problem" : "";
  return `
    <article class="location-card ${escapeHtml(health)}${problemClass}${selected ? " selected" : ""}" ${selectable ? `data-dashboard-location="${escapeHtml(location)}"` : ""}>
      <header>
        <strong>${escapeHtml(dashboardLocationLabel(location))} (${hosts.length})</strong>
        ${problemNames && !cardsLayout ? `<span class="uptime-location-problems">${escapeHtml(problemNames)}</span>` : ""}
      </header>
      <p class="location-card-status">${escapeHtml(locationCountLabel(hosts))}</p>
      ${
        showDevices
          ? `<div class="uptime-location-devices">${hosts.map(renderDashboardHost).join("")}</div>`
          : `<p class="muted">${problems.length ? escapeHtml(problemNames) : "All devices healthy"}</p>`
      }
    </article>
  `;
}

function locationFullName(locationName) {
  const item = locationItemByKey(locationName);
  return item ? locationKey(item) : locationName;
}

function dashboardLocationLabel(locationName) {
  return String(locationFullName(locationName) || locationName || "")
    .split(" / ")
    .join(" • ");
}

function locationRootName(locationName) {
  const item = locationItemByKey(locationName);
  if (!item) return locationName;
  const byId = locationByIdMap();
  let current = item;
  const seen = new Set();
  while (current && current.parent_id && byId[current.parent_id] && !seen.has(current.id)) {
    seen.add(current.id);
    current = byId[current.parent_id];
  }
  return current.name;
}

function renderDashboardWallTile(location, hosts) {
  const health = locationHealth(hosts);
  const fullLocation = dashboardLocationLabel(location);
  return `
    <article class="wall-tile" data-dashboard-location="${escapeHtml(location)}">
      <p class="wall-tile-kicker">${escapeHtml(health === "up" ? "Healthy" : health === "degraded" ? "Warning" : health === "down" ? "Down" : "Unknown")}</p>
      <h3>${escapeHtml(fullLocation)}</h3>
      <p class="wall-tile-count">${hosts.length} device${hosts.length === 1 ? "" : "s"}</p>
      <p>${escapeHtml(locationCountLabel(hosts))}</p>
      ${
        state.dashboardMode === "collapsed"
          ? ""
          : `<div class="wall-tile-devices">${hosts
              .map((host) => {
                if (state.dashboardMode === "expanded") return renderDashboardHost(host);
                return `<span class="wall-device ${escapeHtml(host.last_status || "unknown")}" data-dashboard-host="${host.id}">${escapeHtml(host.name)}</span>`;
              })
              .join("")}</div>`
      }
    </article>
  `;
}

function dashboardRootGroups(groups) {
  const grouped = new Map();
  for (const [location, hosts] of groups) {
    const root = locationRootName(location);
    if (!grouped.has(root)) grouped.set(root, []);
    grouped.get(root).push([location, hosts]);
  }
  return [...grouped.entries()];
}

function renderDashboardRootSection(root, items, innerHtml) {
  const hosts = items.flatMap(([, groupHosts]) => groupHosts);
  const problems = dashboardProblemHosts(hosts);
  return `
    <section class="dashboard-location-section${problems.length ? " has-problem" : ""}">
      <h2>${escapeHtml(root)} (${hosts.length})</h2>
      ${innerHtml}
    </section>
  `;
}

function renderDashboardWall(groups) {
  return dashboardRootGroups(groups)
    .map(([root, items]) =>
      renderDashboardRootSection(
        root,
        items,
        `<div class="wall-grid">${items.map(([location, hosts]) => renderDashboardWallTile(location, hosts)).join("")}</div>`
      )
    )
    .join("");
}

function renderDashboardSummary() {
  const summary = document.getElementById("dashboard-summary");
  if (!summary) return;
  const up = state.hosts.filter((host) => host.last_status === "up").length;
  const degraded = state.hosts.filter((host) => host.last_status === "degraded").length;
  const down = state.hosts.filter((host) => host.last_status === "down").length;
  summary.innerHTML = `
    <span class="uptime-count-devices">${state.hosts.length} devices</span>
    <span class="uptime-count-up">${up} up</span>
    <span class="uptime-count-warning ${degraded ? "alert" : "ok"}">${degraded} warning</span>
    <span class="uptime-count-down ${down ? "alert" : "ok"}">${down} down</span>
  `;
}

function renderDashboard() {
  renderDashboardSummary();
  if (!state.hosts.length) {
    dashboardList.innerHTML = `<div class="empty">No devices to show. Open Config to add the first one.</div>`;
    dashboardList.className = "uptime-list";
    syncDashboardExpandButton();
    return;
  }
  const groups = dashboardLocationGroups(state.hosts);
  state.dashboardLocation = selectedDashboardLocation(groups);
  dashboardList.className = `uptime-list layout-${state.dashboardLayout} mode-${state.dashboardMode}`;

  if (state.dashboardLayout === "cards") {
    dashboardList.innerHTML = dashboardRootGroups(groups)
      .map(([root, items]) =>
        renderDashboardRootSection(
          root,
          items,
          `<div class="location-card-grid">${items
            .map(([location, hosts]) => renderDashboardLocationCard(location, hosts, { selectable: true }))
            .join("")}</div>`
        )
      )
      .join("");
  } else if (state.dashboardLayout === "wall") {
    dashboardList.innerHTML = renderDashboardWall(groups);
  } else if (state.dashboardLayout === "split") {
    const selected = groups.find(([location]) => location === state.dashboardLocation) || groups[0];
    const [location, hosts] = selected;
    dashboardList.innerHTML = `
      <div class="dashboard-split">
        <div class="dashboard-split-locations">
          ${dashboardRootGroups(groups)
            .map(([root, items]) =>
              renderDashboardRootSection(
                root,
                items,
                items
                  .map(([name, groupHosts]) => renderDashboardLocationCard(name, groupHosts, { selectable: true, compact: true }))
                  .join("")
              )
            )
            .join("")}
        </div>
        <div class="dashboard-split-detail">
          ${renderDashboardLocationList(location, hosts)}
        </div>
      </div>
    `;
  } else {
    dashboardList.innerHTML = dashboardRootGroups(groups)
      .map(([root, items]) => {
        const strip = items
          .map(([location, hosts]) => {
            const problems = dashboardProblemHosts(hosts);
            const health = locationHealth(hosts);
            return `<button type="button" class="location-strip-item ${escapeHtml(health)}${problems.length ? " has-problem" : ""}" data-dashboard-location="${escapeHtml(location)}">${escapeHtml(dashboardLocationLabel(location))} · ${escapeHtml(locationCountLabel(hosts))}${problems.length ? ` · ${escapeHtml(problems.map((host) => host.name).join(", "))}` : ""}</button>`;
          })
          .join("");
        const lists = items.map(([location, hosts]) => renderDashboardLocationList(location, hosts)).join("");
        return renderDashboardRootSection(root, items, `<div class="location-strip">${strip}</div>${lists}`);
      })
      .join("");
  }
  syncDashboardExpandButton();
}

function deviceTypeKey(group, deviceType) {
  return `${group}::${deviceType}`;
}

function groupedDeviceTypes(hosts) {
  const groups = new Map();
  for (const host of hosts) {
    const typeName = host.device_type || "Unassigned";
    if (!groups.has(typeName)) groups.set(typeName, []);
    groups.get(typeName).push(host);
  }
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
}

function typeStatusSummary(hosts) {
  const counts = { up: 0, degraded: 0, down: 0, unknown: 0 };
  for (const host of hosts) {
    const status = host.last_status || "unknown";
    counts[status] = (counts[status] || 0) + 1;
  }
  const parts = [];
  if (counts.up) parts.push(`${counts.up} up`);
  if (counts.degraded) parts.push(`${counts.degraded} warning`);
  if (counts.down) parts.push(`${counts.down} down`);
  if (counts.unknown) parts.push(`${counts.unknown} unknown`);
  return parts.join(" · ") || "No status";
}

function renderDeviceCard(host) {
  const tags = (host.tags || [])
    .map((tag) => `<span class="tag">${escapeHtml(tag)}</span>`)
    .join("");
  const methods = (host.connection_methods || [])
    .map((method, index) => {
      const label = method.label || method.type || "connect";
      return `<span class="method-chip">
        <button type="button" class="method-btn" data-action="connect" data-id="${host.id}" data-index="${index}">${escapeHtml(label)}</button>
        <button type="button" class="method-copy" data-action="copy-method" data-id="${host.id}" data-index="${index}" aria-label="Copy ${escapeHtml(label)}">Copy</button>
      </span>`;
    })
    .join("");
  return `
    <article class="card ${escapeHtml(host.last_status || "unknown")}${state.highlightedDeviceId === host.id ? " device-highlight" : ""}" data-device-id="${host.id}">
      <div class="card-head">
        <div>
          <h3>${escapeHtml(host.name)}</h3>
          <p class="meta">${escapeHtml(host.ip_or_hostname)}</p>
        </div>
        <span class="status ${escapeHtml(host.last_status)}">${escapeHtml(formatChecked(host))}</span>
      </div>
      <div class="muted">${renderLocationPathTree(host.location || "No location")} · ${escapeHtml(host.device_type || "No device type")} · ${escapeHtml(host.model || "No model")}</div>
      <div class="tags">${tags}</div>
      <div class="methods">${methods || '<span class="muted">No connection methods</span>'}</div>
      <p class="muted">${escapeHtml(host.last_check_detail || "")}</p>
      <div class="card-actions">
        <button type="button" class="btn ghost" data-action="check" data-id="${host.id}">Check</button>
        <button type="button" class="btn ghost" data-action="copy-ip" data-id="${host.id}">Copy address</button>
        <button type="button" class="btn" data-action="edit" data-id="${host.id}">Edit</button>
        <button type="button" class="btn danger ghost" data-action="delete" data-id="${host.id}">Delete</button>
      </div>
    </article>
  `;
}

function hostsByLocationName(hosts) {
  const groups = new Map();
  for (const host of hosts) {
    const location = host.location || "Unassigned";
    if (!groups.has(location)) groups.set(location, []);
    groups.get(location).push(host);
  }
  return groups;
}

function locationKey(itemOrValue) {
  if (itemOrValue && typeof itemOrValue === "object") {
    return itemOrValue.path || locationPathLabel(itemOrValue);
  }
  const item = locationItemByKey(itemOrValue);
  return item ? item.path || locationPathLabel(item) : String(itemOrValue || "");
}

function locationItemByKey(value) {
  const text = String(value || "").trim();
  if (!text) return null;
  const items = state.catalogs.locations || [];
  const byPath = items.find((item) => (item.path || locationPathLabel(item)) === text);
  if (byPath) return byPath;
  const byName = items.filter((item) => item.name === text);
  return byName.length === 1 ? byName[0] : null;
}

function locationItemByName(name) {
  return locationItemByKey(name);
}

function canonicalLocationKey(value) {
  const item = locationItemByKey(value);
  return item ? locationKey(item) : String(value || "");
}

function migrateSavedLocationKeys() {
  const mapSet = (values) => new Set([...(values || [])].map((value) => canonicalLocationKey(value)));
  state.collapsedDashboardLocations = mapSet(state.collapsedDashboardLocations);
  state.collapsedDevicesLocations = mapSet(state.collapsedDevicesLocations);
  state.collapsedConfigLocations = mapSet(state.collapsedConfigLocations);
  if (state.topologyLocations) state.topologyLocations = mapSet(state.topologyLocations);
  if (state.dashboardLocation) state.dashboardLocation = canonicalLocationKey(state.dashboardLocation);
  const remapPrefixed = (values) =>
    new Set(
      [...(values || [])].map((key) => {
        const index = String(key).indexOf("::");
        if (index === -1) return key;
        return `${canonicalLocationKey(String(key).slice(0, index))}::${String(key).slice(index + 2)}`;
      })
    );
  state.expandedDeviceTypes = remapPrefixed(state.expandedDeviceTypes);
  state.collapsedConfigDeviceTypes = remapPrefixed(state.collapsedConfigDeviceTypes);
}

function expandDevicesLocationPath(locationName) {
  const byId = locationByIdMap();
  let current = locationItemByKey(locationName);
  const seen = new Set();
  state.collapsedDevicesLocations.delete(locationName);
  state.collapsedDevicesLocations.delete(canonicalLocationKey(locationName));
  while (current && !seen.has(current.id)) {
    seen.add(current.id);
    state.collapsedDevicesLocations.delete(locationKey(current));
    state.collapsedDevicesLocations.delete(current.name);
    current = current.parent_id ? byId[current.parent_id] : null;
  }
}

function locationSubtreeHosts(locationName, hostsByLoc) {
  const item = locationItemByKey(locationName);
  const key = item ? locationKey(item) : locationName;
  const hosts = [...(hostsByLoc.get(key) || [])];
  if (!item) return hosts;
  for (const child of locationChildren(item.id)) {
    hosts.push(...locationSubtreeHosts(locationKey(child), hostsByLoc));
  }
  return hosts;
}

function renderDevicesTypeBlocks(group, items) {
  return groupedDeviceTypes(items)
    .map(([deviceType, typeHosts]) => {
      const key = deviceTypeKey(group, deviceType);
      const expanded = state.devicesView === "detail" || state.expandedDeviceTypes.has(key);
      const countLabel = `${typeHosts.length} device${typeHosts.length === 1 ? "" : "s"}`;
      const summary = `
            <button type="button" class="device-type-summary" data-action="toggle-device-type" data-type-key="${escapeHtml(key)}" aria-expanded="${expanded ? "true" : "false"}">
              <strong>${escapeHtml(deviceType)}</strong>
              <span>${escapeHtml(countLabel)}</span>
              <span class="muted">${escapeHtml(typeStatusSummary(typeHosts))}</span>
            </button>
          `;
      const details = expanded
        ? `<div class="cards nested-devices">${typeHosts.map(renderDeviceCard).join("")}</div>`
        : "";
      return `<section class="device-type-block">${summary}${details}</section>`;
    })
    .join("");
}

function renderDevicesLocationGroup(locationRef, hostsByLoc, depth = 0) {
  const item = locationRef && typeof locationRef === "object" ? locationRef : locationItemByKey(locationRef);
  const locationName = item ? locationKey(item) : String(locationRef || "");
  const displayName = item ? item.name : locationName;
  const subtree = locationSubtreeHosts(locationName, hostsByLoc);
  if (!subtree.length) return "";
  const collapsed = state.collapsedDevicesLocations.has(locationName);
  const childHtml = item
    ? locationChildren(item.id)
        .map((child) => renderDevicesLocationGroup(child, hostsByLoc, depth + 1))
        .join("")
    : "";
  const direct = hostsByLoc.get(locationName) || [];
  return `
    <section class="group device-location location-rel-node${depth ? " nested" : ""}${collapsed ? " collapsed" : ""}" style="--location-depth: ${depth}">
      <h2>
        <button type="button" class="catalog-collapse" data-collapse-devices-location="${escapeHtml(locationName)}" aria-expanded="${collapsed ? "false" : "true"}" aria-label="${collapsed ? "Expand" : "Collapse"} ${escapeHtml(displayName)}">${collapsed ? "▸" : "▾"}</button>
        <span>${escapeHtml(displayName)} (${subtree.length})</span>
      </h2>
      <div class="device-location-body"${collapsed ? " hidden" : ""}>
        ${direct.length ? renderDevicesTypeBlocks(locationName, direct) : ""}
        ${childHtml ? `<div class="location-rel-branch">${childHtml}</div>` : ""}
      </div>
    </section>
  `;
}

function renderDevicesLocationTree(hosts) {
  const hostsByLoc = hostsByLocationName(hosts);
  const known = new Set((state.catalogs.locations || []).map((item) => locationKey(item)));
  const roots = locationChildren(null)
    .map((item) => renderDevicesLocationGroup(item, hostsByLoc, 0))
    .join("");
  const extras = [...hostsByLoc.keys()]
    .filter((name) => !known.has(name) && !locationItemByKey(name))
    .sort((a, b) => a.localeCompare(b))
    .map((name) => renderDevicesLocationGroup(name, hostsByLoc, 0))
    .join("");
  return `<div class="location-rel-tree">${roots}${extras}</div>`;
}

function renderDevices() {
  const hosts = filteredHosts();
  const summaryBtn = document.getElementById("devices-summary-btn");
  const detailBtn = document.getElementById("devices-detail-btn");
  if (summaryBtn && detailBtn) {
    summaryBtn.classList.toggle("active", state.devicesView === "summary");
    detailBtn.classList.toggle("active", state.devicesView === "detail");
  }
  if (!state.hosts.length) {
    board.innerHTML = `<div class="empty">No hosts yet. Add devices from Config.</div>`;
    return;
  }
  if (!hosts.length) {
    board.innerHTML = `<div class="empty">No hosts match the current filters.</div>`;
    return;
  }

  if (state.groupBy === "location") {
    board.innerHTML = renderDevicesLocationTree(hosts);
    scheduleLocationRelationAlign(board);
    return;
  }

  board.innerHTML = groupedHosts(hosts)
    .map(([group, items]) => {
      return `<section class="group device-location"><h2>${escapeHtml(group)}</h2>${renderDevicesTypeBlocks(group, items)}</section>`;
    })
    .join("");
}

function catalogKeyToState(key) {
  return {
    locations: "locations",
    "device-types": "device_types",
  }[key];
}

function locationByIdMap() {
  return Object.fromEntries((state.catalogs.locations || []).map((item) => [item.id, item]));
}

function locationParentId(item) {
  return item && item.parent_id ? item.parent_id : null;
}

function locationChildren(parentId) {
  const pid = parentId || null;
  return (state.catalogs.locations || []).filter((item) => locationParentId(item) === pid);
}

function locationDescendantIds(optionId) {
  const ids = new Set();
  const walk = (parentId) => {
    for (const child of locationChildren(parentId)) {
      ids.add(child.id);
      walk(child.id);
    }
  };
  walk(optionId);
  return ids;
}

function locationPathLabel(item) {
  if (!item) return "";
  const byId = locationByIdMap();
  const parts = [];
  const seen = new Set();
  let current = item;
  while (current && !seen.has(current.id)) {
    seen.add(current.id);
    parts.unshift(current.name);
    current = current.parent_id ? byId[current.parent_id] : null;
  }
  return parts.join(" / ");
}

function locationDepth(item) {
  const byId = locationByIdMap();
  let depth = 0;
  let current = item;
  const seen = new Set();
  while (current && current.parent_id && byId[current.parent_id] && !seen.has(current.id)) {
    seen.add(current.id);
    current = byId[current.parent_id];
    depth += 1;
  }
  return depth;
}

function locationDisplayName(locationName) {
  const item = locationItemByKey(locationName);
  if (item) return item.name;
  const text = String(locationName || "").trim();
  if (!text) return "";
  const parts = text.split(" / ");
  return parts[parts.length - 1] || text;
}

function locationAncestorItems(locationName) {
  const item = locationItemByKey(locationName);
  if (!item) return [];
  const byId = locationByIdMap();
  const chain = [];
  const seen = new Set();
  let current = item;
  while (current && !seen.has(current.id)) {
    seen.add(current.id);
    chain.unshift(current);
    current = current.parent_id ? byId[current.parent_id] : null;
  }
  return chain;
}

function renderLocationPathTree(locationName) {
  const chain = locationAncestorItems(locationName);
  if (!chain.length) {
    return `<span class="location-path-name">${escapeHtml(locationDisplayName(locationName) || locationName || "No location")}</span>`;
  }
  const renderChain = (index) => {
    const item = chain[index];
    const child = index + 1 < chain.length ? `<ul>${renderChain(index + 1)}</ul>` : "";
    return `<li class="location-rel-node"><span>${escapeHtml(item.name)}</span>${child}</li>`;
  };
  return `<ul class="location-rel-tree location-path-tree">${renderChain(0)}</ul>`;
}

function locationTreeChoiceSet(blockedIds = new Set()) {
  return (state.catalogs.locations || []).filter((item) => !blockedIds.has(item.id));
}

function renderLocationChoiceTree(selectedValue, { valueMode = "path", blockedIds = new Set(), emptyLabel = "Select…" } = {}) {
  const renderNodes = (parentId) =>
    locationChildren(parentId)
      .filter((item) => !blockedIds.has(item.id))
      .map((item) => {
        const value = valueMode === "id" ? String(item.id) : locationKey(item);
        const childHtml = renderNodes(item.id);
        return `
          <li class="location-rel-node">
            <button type="button" class="location-picker-choice${String(selectedValue) === value ? " selected" : ""}" data-location-pick="${escapeHtml(value)}">${escapeHtml(item.name)}</button>
            ${childHtml ? `<ul>${childHtml}</ul>` : ""}
          </li>
        `;
      })
      .join("");
  const tree = renderNodes(null);
  const extras = locationTreeChoiceSet(blockedIds).length
    ? ""
    : (state.meta.locations || [])
        .map(
          (name) =>
            `<li class="location-rel-node"><button type="button" class="location-picker-choice${selectedValue === name ? " selected" : ""}" data-location-pick="${escapeHtml(name)}">${escapeHtml(locationDisplayName(name))}</button></li>`
        )
        .join("");
  return `
    <ul class="location-rel-tree">
      <li class="location-rel-node">
        <button type="button" class="location-picker-choice${!selectedValue ? " selected" : ""}" data-location-pick="">${escapeHtml(emptyLabel)}</button>
      </li>
      ${tree}${extras}
    </ul>
  `;
}

function locationPickerHost(select) {
  return select.closest(".location-picker");
}

function ensureLocationPicker(select) {
  let host = locationPickerHost(select);
  if (host) return host;
  host = document.createElement("div");
  host.className = "location-picker";
  select.classList.add("location-picker-value");
  select.parentNode.insertBefore(host, select);
  host.appendChild(select);
  const button = document.createElement("button");
  button.type = "button";
  button.className = "location-picker-btn";
  button.setAttribute("aria-haspopup", "listbox");
  button.setAttribute("aria-expanded", "false");
  const menu = document.createElement("div");
  menu.className = "location-picker-menu";
  menu.hidden = true;
  host.appendChild(button);
  host.appendChild(menu);
  return host;
}

function locationPickerSelectedLabel(select) {
  const parentMode = select.hasAttribute("data-location-parent");
  if (!select.value) return parentMode ? "Top level" : "Select…";
  if (parentMode) {
    const item = locationByIdMap()[Number(select.value)];
    return item ? renderLocationPathTree(locationKey(item)) : "Top level";
  }
  return renderLocationPathTree(select.value);
}

function syncLocationPicker(select) {
  if (!select) return;
  const host = ensureLocationPicker(select);
  const button = host.querySelector(".location-picker-btn");
  const menu = host.querySelector(".location-picker-menu");
  const parentMode = select.hasAttribute("data-location-parent");
  const blockedIds = new Set();
  if (parentMode) {
    const itemId = Number(select.dataset.locationParent);
    blockedIds.add(itemId);
    for (const id of locationDescendantIds(itemId)) blockedIds.add(id);
  }
  button.disabled = select.disabled;
  button.innerHTML = `${locationPickerSelectedLabel(select)}<span aria-hidden="true">▾</span>`;
  button.setAttribute("aria-expanded", menu.hidden ? "false" : "true");
  menu.innerHTML = renderLocationChoiceTree(select.value, {
    valueMode: parentMode ? "id" : "path",
    blockedIds,
    emptyLabel: parentMode ? "Top level" : "Select…",
  });
  if (!menu.hidden) scheduleLocationRelationAlign(menu);
}

function closeLocationPickers(except = null) {
  document.querySelectorAll(".location-picker").forEach((host) => {
    if (host === except) return;
    const menu = host.querySelector(".location-picker-menu");
    const button = host.querySelector(".location-picker-btn");
    if (menu) menu.hidden = true;
    if (button) button.setAttribute("aria-expanded", "false");
  });
}

function toggleLocationPicker(host) {
  const menu = host.querySelector(".location-picker-menu");
  const select = host.querySelector("select");
  if (!menu || !select || select.disabled) return;
  const open = menu.hidden;
  closeLocationPickers(open ? host : null);
  if (open) syncLocationPicker(select);
  menu.hidden = !open;
  host.querySelector(".location-picker-btn")?.setAttribute("aria-expanded", open ? "true" : "false");
  if (open) scheduleLocationRelationAlign(menu);
}

function applyLocationPick(choice) {
  const host = choice.closest(".location-picker");
  const select = host && host.querySelector("select");
  if (!select) return;
  select.value = choice.dataset.locationPick || "";
  closeLocationPickers();
  syncLocationPicker(select);
  select.dispatchEvent(new Event("change", { bubbles: true }));
}

function fillLocationSelect(id, selected = "") {
  const select = document.getElementById(id);
  if (!select) return;
  const items = state.catalogs.locations || [];
  const values = items.length ? items : (state.meta.locations || []).map((name) => ({ name, path: name }));
  const selectedPath = canonicalLocationKey(selected);
  const options = [`<option value="">Select…</option>`].concat(
    values.map((item) => {
      const name = item.name || item;
      const path = item.id ? locationKey(item) : name;
      return `<option value="${escapeHtml(path)}" ${path === selectedPath || path === selected ? "selected" : ""}>${escapeHtml(path)}</option>`;
    })
  );
  select.innerHTML = options.join("");
  select.disabled = values.length === 0;
  syncLocationPicker(select);
}

function fillSelect(id, values, selected = "") {
  const select = document.getElementById(id);
  const options = [`<option value="">Select…</option>`].concat(
    values.map(
      (value) =>
        `<option value="${escapeHtml(value)}" ${value === selected ? "selected" : ""}>${escapeHtml(value)}</option>`
    )
  );
  select.innerHTML = options.join("");
  select.disabled = values.length === 0;
}

function isDiscoveredType(item) {
  return item?.name === "Discovered" || item?.group_name === "Discovered";
}

function visibleDeviceTypes() {
  return (state.catalogs.device_types || []).filter((item) => !isDiscoveredType(item));
}

function syncDiscoveredTypeSelect(select) {
  if (!select) return;
  select.classList.toggle("discovered-type", select.id === "field-device-type" && select.value === "Discovered");
}

function fillDeviceTypeSelect(id, selected = "") {
  const select = document.getElementById(id);
  const types = visibleDeviceTypes();
  const groups = new Map();
  for (const item of types) {
    const group = item.group_name || "Ungrouped";
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push(item.name);
  }
  const parts = [`<option value="">Select…</option>`];
  if (id === "field-device-type" && selected === "Discovered") {
    parts.push(`<option value="Discovered" selected hidden disabled>Discovered</option>`);
  }
  for (const [group, names] of groups.entries()) {
    parts.push(`<optgroup label="${escapeHtml(group)}">`);
    for (const name of names) {
      parts.push(
        `<option value="${escapeHtml(name)}" ${name === selected ? "selected" : ""}>${escapeHtml(name)}</option>`
      );
    }
    parts.push("</optgroup>");
  }
  select.innerHTML = parts.join("");
  select.disabled = types.length === 0 && selected !== "Discovered";
  syncDiscoveredTypeSelect(select);
}

function visibleDeviceTypeGroups() {
  return (state.catalogs.device_type_groups || []).filter((item) => item.name !== "Discovered");
}

function orderedDeviceTypeGroupNames() {
  const names = (state.catalogs.device_type_groups || []).map((item) => item.name);
  return ["Discovered", ...names.filter((name) => name !== "Discovered")];
}

function pinDiscoveredGroupFirst(list) {
  const discovered = [...list.children].find((child) => child.dataset.sortGroup === "Discovered");
  if (discovered && list.firstElementChild !== discovered) {
    list.insertBefore(discovered, list.firstElementChild);
  }
}

function pinnedDiscoveredGroupIds(ids) {
  const discovered = (state.catalogs.device_type_groups || []).find((item) => item.name === "Discovered");
  if (!discovered) return ids;
  return [discovered.id, ...ids.filter((id) => id !== discovered.id)];
}

function fillGroupSelect(select, selected = "") {
  const groups = visibleDeviceTypeGroups().map((item) => item.name);
  select.innerHTML = [`<option value="">Select group…</option>`]
    .concat(
      groups.map(
        (name) =>
          `<option value="${escapeHtml(name)}" ${name === selected ? "selected" : ""}>${escapeHtml(name)}</option>`
      )
    )
    .join("");
  select.disabled = groups.length === 0;
}

function fillCatalogDropdowns(selected = {}) {
  fillLocationSelect(
    "config-location",
    selected.location ?? document.getElementById("config-location").value
  );
  fillDeviceTypeSelect(
    "config-device-type",
    selected.device_type ?? document.getElementById("config-device-type").value
  );
  fillLocationSelect(
    "field-location",
    selected.location ?? document.getElementById("field-location").value
  );
  fillDeviceTypeSelect(
    "field-device-type",
    selected.device_type ?? document.getElementById("field-device-type").value
  );
  fillLocationSelect(
    "discover-location",
    document.getElementById("discover-location").value
  );
  fillDiscoverSources();
  const groupSelect = document.querySelector('.catalog-form[data-catalog="device-types"] select[name="group"]');
  if (groupSelect) {
    fillGroupSelect(groupSelect, groupSelect.value);
  }
}

function setConfigView(view) {
  state.configView = view;
  document.querySelectorAll("[data-config-view]").forEach((button) => {
    button.classList.toggle("active", button.dataset.configView === view);
  });
  document.getElementById("config-panel-locations").hidden = view !== "locations";
  document.getElementById("config-panel-device-types").hidden = view !== "device-types";
  document.getElementById("config-panel-integrations").hidden = view !== "integrations";
  document.getElementById("config-panel-discover").hidden = view !== "discover";
  document.getElementById("config-panel-devices").hidden = view !== "devices";
  document.getElementById("config-panel-users").hidden = view !== "users";
  const updatesPanel = document.getElementById("config-panel-updates");
  if (updatesPanel) updatesPanel.hidden = view !== "updates";
  if (view !== "users") {
    clearCreateUserRecovery();
  }
  if (view !== "devices") {
    setAddDeviceFormVisible(false);
  }
  if (view !== "integrations") {
    setIntegrationFormVisible(false);
  }
  if (view === "integrations") {
    renderIntegrationList();
  }
  if (view === "discover") {
    fillDiscoverSources();
    renderDiscoverResults();
  }
  if (view === "users" && isAdmin()) {
    loadUsers().catch((error) => showToast(error.message));
  }
  if (view === "updates") {
    renderUpdateChrome();
  }
  scheduleLocationRelationAlign();
}

function integrationCatalog() {
  return state.integrations.catalog || [];
}

function selectedIntegration() {
  const vendorId = document.getElementById("integration-provider")?.value || "";
  return integrationCatalog().find((item) => item.id === vendorId) || null;
}

function savedIntegration(vendorId) {
  return (state.integrations.saved || []).find((item) => item.vendor === vendorId) || null;
}

function categoryLabel(categoryId) {
  const match = (state.integrations.categories || []).find((item) => item.id === categoryId);
  return match ? match.name : categoryId;
}

function fillDiscoverSources() {
  const select = document.getElementById("discover-source");
  if (!select) {
    return;
  }
  const current = select.value;
  const sources = [{ id: "local", name: "Local network scan" }].concat(
    (state.integrations.saved || [])
      .filter((item) => item.discover && item.configured)
      .map((item) => ({ id: item.vendor, name: item.name }))
  );
  select.innerHTML = [`<option value="">Select…</option>`]
    .concat(
      sources.map(
        (item) => `<option value="${escapeHtml(item.id)}" ${item.id === current ? "selected" : ""}>${escapeHtml(item.name)}</option>`
      )
    )
    .join("");
  if (![...select.options].some((option) => option.value === current)) {
    select.value = "";
  }
  syncDiscoverRanges();
}

function discoverRangeValues() {
  return [...document.querySelectorAll("#discover-range-list input[name='networks']")]
    .map((input) => input.value.trim())
    .filter(Boolean);
}

function isCidrRange(value) {
  return /^(?:\d{1,3}\.){3}\d{1,3}\/\d{1,2}$/.test(value.trim());
}

function renderDiscoverRangeRow(value = "", removable = false) {
  return `
    <div class="discover-range-row">
      <input name="networks" maxlength="32" placeholder="192.168.1.0/24" value="${escapeHtml(value)}" ${removable ? "" : "required"} />
      <button type="button" class="btn ghost" data-remove-discover-range ${removable ? "" : "hidden"}>Remove</button>
    </div>
  `;
}

function renderDiscoverRanges(values) {
  const list = document.getElementById("discover-range-list");
  if (!list) return;
  const ranges = values.length ? values : [""];
  list.innerHTML = ranges.map((value, index) => renderDiscoverRangeRow(value, ranges.length > 1 || index > 0)).join("");
  const inputs = [...list.querySelectorAll("input[name='networks']")];
  inputs.forEach((input, index) => {
    input.required = index === 0;
  });
}

async function ensureDiscoverRanges() {
  const list = document.getElementById("discover-range-list");
  const status = document.getElementById("discover-ranges-status");
  if (!list) return;
  if (state.discoverDhcpLoaded && list.children.length) return;
  if (status) {
    status.textContent = "Loading DHCP scopes from the firewall…";
  }
  let values = [""];
  try {
    const payload = await api("/api/discovery/dhcp-scopes");
    if (Array.isArray(payload.networks) && payload.networks.length) {
      values = payload.networks;
    }
    const names = (payload.scopes || []).map((item) => item.name).filter(Boolean);
    if (status) {
      status.textContent = names.length
        ? `Loaded DHCP scopes: ${names.join(", ")}. Each range must stay in CIDR form.`
        : "Enter each range in CIDR form, for example 192.168.1.0/24.";
    }
    state.discoverDhcpLoaded = true;
  } catch (error) {
    if (status) {
      status.textContent = error.message;
    }
    state.discoverDhcpLoaded = false;
  }
  if (!list.children.length || !discoverRangeValues().length) {
    renderDiscoverRanges(values);
  }
}

function syncDiscoverRanges() {
  const block = document.getElementById("discover-ranges");
  const source = document.getElementById("discover-source");
  if (!block || !source) return;
  const local = source.value === "local";
  block.hidden = !local;
  block.querySelectorAll("input[name='networks']").forEach((input) => {
    input.disabled = !local;
    input.required = local && input === block.querySelector("input[name='networks']");
  });
  if (local) {
    ensureDiscoverRanges();
  }
}

function renderVendorFields(vendor, fields = {}) {
  const hint = document.getElementById("vendor-hint");
  const container = document.getElementById("vendor-fields");
  const docs = document.getElementById("vendor-docs-btn");
  if (!vendor) {
    container.innerHTML = "";
    hint.textContent = "";
    docs.hidden = true;
    docs.dataset.docsUrl = "";
    return;
  }
  hint.textContent = vendor.hint || "";
  docs.hidden = !vendor.docs_url;
  docs.dataset.docsUrl = vendor.docs_url || "";
  container.innerHTML = vendor.fields
    .map((field) => {
      const secret = Boolean(field.secret);
      const saved = Boolean(fields[`has_${field.key}`]);
      const value = secret ? "" : fields[field.key] || "";
      const placeholder = secret && saved ? "Leave blank to keep the saved value" : field.placeholder || "";
      return `
        <label class="${field.full ? "full" : ""}">
          ${escapeHtml(field.label)}
          <input
            data-vendor-field="${escapeHtml(field.key)}"
            type="${escapeHtml(field.type || "text")}"
            maxlength="255"
            placeholder="${escapeHtml(placeholder)}"
            value="${escapeHtml(value)}"
            ${field.required && !(secret && saved) ? "required" : ""}
            autocomplete="${secret ? "new-password" : "off"}"
          />
        </label>
      `;
    })
    .join("");
}

function fillIntegrationProviders(categoryId, selectedId = "") {
  const select = document.getElementById("integration-provider");
  const providers = integrationCatalog().filter((item) => item.category === categoryId);
  select.innerHTML = [`<option value="">Select provider…</option>`]
    .concat(
      providers.map(
        (item) =>
          `<option value="${escapeHtml(item.id)}" ${item.id === selectedId ? "selected" : ""}>${escapeHtml(item.name)}</option>`
      )
    )
    .join("");
}

function fillIntegrationForm(vendorId = "") {
  const categorySelect = document.getElementById("integration-category");
  const categories = state.integrations.categories || [];
  const saved = vendorId ? savedIntegration(vendorId) : null;
  const vendor = vendorId ? integrationCatalog().find((item) => item.id === vendorId) : null;
  const categoryId = vendor?.category || categorySelect.value || categories[0]?.id || "network";
  categorySelect.innerHTML = categories
    .map((item) => `<option value="${escapeHtml(item.id)}" ${item.id === categoryId ? "selected" : ""}>${escapeHtml(item.name)}</option>`)
    .join("");
  fillIntegrationProviders(categoryId, vendorId);
  renderVendorFields(vendor, saved?.fields || {});
  document.getElementById("integration-form-title").textContent = vendor ? `Edit ${vendor.name}` : "Add integration";
  const status = document.getElementById("controller-status");
  if (!vendor) {
    status.textContent = "Pick a category and provider to enter API connection details.";
    return;
  }
  status.textContent = saved?.configured
    ? `${vendor.name} settings are saved. Test the connection to confirm access.`
    : `Enter the ${vendor.name} API details, then save and test the connection.`;
}

function renderIntegrationList() {
  const list = document.getElementById("integration-list");
  const saved = state.integrations.saved || [];
  if (!saved.length) {
    list.innerHTML = `<p class="muted">No integrations saved yet. Add a network controller, platform, or cloud monitoring connection.</p>`;
    return;
  }
  const groups = new Map();
  for (const item of saved) {
    const key = item.category || "network";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(item);
  }
  const order = (state.integrations.categories || []).map((item) => item.id);
  list.innerHTML = [...groups.entries()]
    .sort(([a], [b]) => order.indexOf(a) - order.indexOf(b))
    .map(
      ([category, items]) => `
        <section class="integration-group">
          <h4>${escapeHtml(categoryLabel(category))}</h4>
          ${items
            .map(
              (item) => `
                <article class="integration-card">
                  <div>
                    <strong>${escapeHtml(item.name)}</strong>
                    <div class="muted">${escapeHtml(item.url || "Saved connection")} · ${item.configured ? "Ready" : "Needs details"}</div>
                  </div>
                  <div class="integration-card-actions">
                    <button type="button" class="btn ghost" data-integration-test="${escapeHtml(item.vendor)}">Test</button>
                    <button type="button" class="btn" data-integration-edit="${escapeHtml(item.vendor)}">Edit</button>
                  </div>
                </article>
              `
            )
            .join("")}
        </section>
      `
    )
    .join("");
}

function setIntegrationFormVisible(visible) {
  integrationForm.hidden = !visible;
  const button = document.getElementById("add-integration-btn");
  button.setAttribute("aria-expanded", visible ? "true" : "false");
  if (!visible) {
    document.getElementById("controller-error").hidden = true;
    document.getElementById("vendor-fields").innerHTML = "";
  }
}

function readVendorFields() {
  const fields = {};
  document.querySelectorAll("[data-vendor-field]").forEach((input) => {
    fields[input.dataset.vendorField] = input.value;
  });
  return fields;
}

function locationParentOptions(item) {
  const blocked = locationDescendantIds(item.id);
  blocked.add(item.id);
  const current = locationParentId(item);
  return [`<option value="" ${current ? "" : "selected"}>Top level</option>`]
    .concat(
      (state.catalogs.locations || [])
        .filter((entry) => !blocked.has(entry.id))
        .map(
          (entry) =>
            `<option value="${entry.id}" ${current === entry.id ? "selected" : ""}>${escapeHtml(entry.name)}</option>`
        )
    )
    .join("");
}

function renderLocationTreeNodes(parentId, depth = 0) {
  return locationChildren(parentId)
    .map((item) => {
      const children = locationChildren(item.id);
      const collapsed = state.collapsedConfigLocationTree.has(item.id);
      const adding = state.addingSublocationParentId === item.id;
      const editing = state.editingLocations;
      const drafts = state.locationEditDrafts || {};
      const childHtml = children.length
        ? `<div class="location-tree-children location-rel-branch" data-sort-list="locations" data-sort-parent="${item.id}"${collapsed ? " hidden" : ""}>${renderLocationTreeNodes(item.id, depth + 1)}</div>`
        : "";
      const addForm = adding
        ? `<form class="catalog-form location-sub-form" data-sublocation-form="${item.id}">
            <input name="name" maxlength="120" placeholder="Add a sublocation, e.g. Rack 1" required />
            <button type="submit" class="btn primary">Add sublocation</button>
          </form>`
        : "";
      return `
        <section class="location-tree-node location-rel-node${collapsed ? " collapsed" : ""}"${editing ? "" : ` draggable="true"`} data-sort-item data-sort-id="${item.id}" style="--location-depth: ${depth}">
          <div class="catalog-item location-tree-row">
            <div class="location-tree-label">
              ${
                children.length
                  ? `<button type="button" class="catalog-collapse" data-collapse-location-tree="${item.id}" aria-expanded="${collapsed ? "false" : "true"}" aria-label="${collapsed ? "Expand" : "Collapse"} ${escapeHtml(item.name)}">${collapsed ? "▸" : "▾"}</button>`
                  : `<span class="location-tree-spacer" aria-hidden="true"></span>`
              }
              <span class="drag-handle" aria-hidden="true">⋮⋮</span>
              ${
                editing
                  ? `<input data-edit-location-name data-edit-id="${item.id}" maxlength="120" value="${escapeHtml(drafts[item.id] ?? item.name)}" />`
                  : `<span>${escapeHtml(item.name)}</span>`
              }
            </div>
            <button type="button" class="btn ghost location-tree-add" data-add-sublocation="${item.id}">Add sublocation</button>
            <select data-location-parent="${item.id}" aria-label="Move ${escapeHtml(item.name)} under">
              ${locationParentOptions(item)}
            </select>
            <button type="button" class="btn danger ghost location-tree-delete" data-catalog-delete="locations" data-id="${item.id}">Delete</button>
          </div>
          ${addForm}
          ${childHtml}
        </section>
      `;
    })
    .join("");
}

function renderLocationTree() {
  const list = document.querySelector('[data-catalog-list="locations"]');
  if (!list) return;
  const items = state.catalogs.locations || [];
  if (!items.length) {
    list.innerHTML = `<p class="muted">No options yet. Add the first one above.</p>`;
    return;
  }
  const active = list.querySelector("[data-sublocation-form] input[name='name']");
  const draft = active
    ? {
        value: active.value,
        start: active.selectionStart,
        end: active.selectionEnd,
        focused: document.activeElement === active,
      }
    : null;
  const focusedEdit = document.activeElement?.closest?.("[data-edit-location-name]");
  const editFocus = focusedEdit
    ? {
        id: focusedEdit.dataset.editId,
        start: focusedEdit.selectionStart,
        end: focusedEdit.selectionEnd,
      }
    : null;
  state.locationEditDrafts = catalogEditDrafts("[data-edit-location-name]");
  const editBtn = document.getElementById("edit-locations-btn");
  if (editBtn) editBtn.textContent = state.editingLocations ? "Save" : "Edit";
  list.innerHTML = renderLocationTreeNodes(null);
  list.querySelectorAll("select[data-location-parent]").forEach((select) => syncLocationPicker(select));
  scheduleLocationRelationAlign(list);
  if (state.editingLocations && editFocus) {
    const input = list.querySelector(`[data-edit-location-name][data-edit-id="${editFocus.id}"]`);
    if (input) {
      input.focus();
      if (editFocus.start != null && editFocus.end != null) input.setSelectionRange(editFocus.start, editFocus.end);
    }
  } else if (state.addingSublocationParentId) {
    const input = list.querySelector(`[data-sublocation-form="${state.addingSublocationParentId}"] input[name="name"]`);
    if (input && draft) {
      input.value = draft.value;
      if (draft.focused) {
        input.focus();
        if (draft.start != null && draft.end != null) input.setSelectionRange(draft.start, draft.end);
      }
    } else if (input && state.addingSublocationFocus) {
      input.focus();
    }
  }
  state.addingSublocationFocus = false;
}

function catalogEditDrafts(selector) {
  const drafts = {};
  document.querySelectorAll(selector).forEach((input) => {
    drafts[input.dataset.editId] = input.value;
  });
  return drafts;
}

function syncDeviceTypeEditButtons() {
  const groupsBtn = document.getElementById("edit-device-type-groups-btn");
  const typesBtn = document.getElementById("edit-device-types-btn");
  if (groupsBtn) groupsBtn.textContent = state.editingDeviceTypeGroups ? "Save" : "Edit";
  if (typesBtn) typesBtn.textContent = state.editingDeviceTypes ? "Save" : "Edit";
}

function renderCatalogs() {
  renderLocationTree();
  const groupDrafts = catalogEditDrafts("[data-edit-group-name]");
  const typeDrafts = catalogEditDrafts("[data-edit-device-type-name]");
  syncDeviceTypeEditButtons();
  const mapping = {
    "device-type-groups": visibleDeviceTypeGroups(),
  };
  Object.entries(mapping).forEach(([key, items]) => {
    const list = document.querySelector(`[data-catalog-list="${key}"]`);
    if (!items.length) {
      list.innerHTML = `<p class="muted">No options yet. Add the first one above.</p>`;
      return;
    }
    const editing = state.editingDeviceTypeGroups;
    list.innerHTML = items
      .map(
        (item) => `
          <div class="catalog-item"${editing ? "" : ` draggable="true"`} data-sort-item data-sort-id="${item.id}">
            <span class="drag-handle" aria-hidden="true">⋮⋮</span>
            ${
              editing
                ? `<input data-edit-group-name data-edit-id="${item.id}" maxlength="120" value="${escapeHtml(groupDrafts[item.id] ?? item.name)}" />`
                : `<span>${escapeHtml(item.name)}</span>`
            }
            <button type="button" class="btn danger ghost" data-catalog-delete="${escapeHtml(key)}" data-id="${item.id}">Delete</button>
          </div>
        `
      )
      .join("");
  });

  const typeList = document.querySelector('[data-catalog-list="device-types"]');
  const types = visibleDeviceTypes();
  if (!types.length) {
    typeList.innerHTML = `<p class="muted">No device types yet. Add a group, then add types under it.</p>`;
    return;
  }
  const grouped = new Map();
  for (const item of types) {
    const group = item.group_name || "Ungrouped";
    if (group === "Discovered") continue;
    if (!grouped.has(group)) grouped.set(group, []);
    grouped.get(group).push(item);
  }
  const orderedGroups = visibleDeviceTypeGroups().map((item) => item.name);
  for (const group of grouped.keys()) {
    if (!orderedGroups.includes(group)) orderedGroups.push(group);
  }
  const groupIds = new Map((state.catalogs.device_type_groups || []).map((item) => [item.name, item.id]));
  typeList.innerHTML = orderedGroups
    .filter((group) => grouped.has(group))
    .map((group) => {
      const items = grouped.get(group) || [];
      const collapsed = state.collapsedConfigGroups.has(group);
      const editing = state.editingDeviceTypes;
      const rows = items
        .map(
          (item) => `
            <div class="catalog-item"${editing ? "" : ` draggable="true"`} data-sort-item data-sort-id="${item.id}">
              <span class="drag-handle" aria-hidden="true">⋮⋮</span>
              ${
                editing
                  ? `<input data-edit-device-type-name data-edit-id="${item.id}" maxlength="80" value="${escapeHtml(typeDrafts[item.id] ?? item.name)}" />`
                  : `<span>${escapeHtml(item.name)}</span>`
              }
              <div class="config-device-actions">
                <select data-device-type-group="${item.id}">
                  ${item.group_name ? "" : `<option value="" selected>Ungrouped</option>`}
                  ${visibleDeviceTypeGroups()
                    .map(
                      (entry) =>
                        `<option value="${escapeHtml(entry.name)}" ${entry.name === item.group_name ? "selected" : ""}>${escapeHtml(entry.name)}</option>`
                    )
                    .join("")}
                </select>
                <button type="button" class="btn danger ghost" data-catalog-delete="device-types" data-id="${item.id}">Delete</button>
              </div>
            </div>
          `
        )
        .join("");
      const groupId = groupIds.get(group) || "";
      return `<section class="catalog-group${collapsed ? " collapsed" : ""}"${editing ? "" : ` draggable="true"`} data-sort-item data-sort-id="${groupId}" data-sort-list="device-types" data-sort-group="${escapeHtml(group)}"><h4><button type="button" class="catalog-collapse" data-collapse-group="${escapeHtml(group)}" aria-expanded="${collapsed ? "false" : "true"}" aria-label="${collapsed ? "Expand" : "Collapse"} ${escapeHtml(group)}">${collapsed ? "▸" : "▾"}</button><span class="drag-handle" aria-hidden="true">⋮⋮</span>${escapeHtml(group)} (${items.length})</h4><div class="catalog-group-items" data-sort-list="device-types" data-sort-group="${escapeHtml(group)}"${collapsed ? " hidden" : ""}>${rows}</div></section>`;
    })
    .join("");
}

function renderConfigDevice(host) {
  const methods = (host.connection_methods || [])
    .map((method) => {
      const label = method.label || method.type || "method";
      return `<li>${escapeHtml(label)} · ${escapeHtml(method.target || "")}</li>`;
    })
    .join("");
  const discovered = (host.device_type || "") === "Discovered";
  const icon = host.icon
    ? `<img class="config-device-icon" src="${escapeHtml(host.icon)}" alt="" />`
    : `<span class="config-device-icon placeholder" aria-hidden="true"></span>`;
  return `
    <div class="config-device${discovered ? " discovered-device" : ""}" draggable="true" data-sort-item data-sort-id="${host.id}">
      <span class="drag-handle" aria-hidden="true">⋮⋮</span>
      ${icon}
      <div class="config-device-body">
        <div class="config-device-line">
          <strong class="config-device-name">${escapeHtml(host.name)}</strong>
          <span class="config-device-type">${escapeHtml(host.device_type || "No device type")}</span>
          <span class="config-device-address">${escapeHtml(host.ip_or_hostname)}</span>
        </div>
        ${methods ? `<ul class="config-method-list">${methods}</ul>` : `<p class="muted">No connection methods</p>`}
      </div>
      <div class="config-device-actions">
        <button type="button" class="btn" data-action="edit" data-id="${host.id}">Edit</button>
        <button type="button" class="btn danger ghost" data-action="delete" data-id="${host.id}">Delete</button>
      </div>
    </div>
  `;
}

function orderedConfigDeviceTypes(hosts) {
  const grouped = new Map();
  for (const host of hosts) {
    const typeName = host.device_type || "Unassigned";
    if (!grouped.has(typeName)) grouped.set(typeName, []);
    grouped.get(typeName).push(host);
  }
  return [...grouped.entries()];
}

function renderConfigLocationTypeBlocks(location, hosts) {
  return orderedConfigDeviceTypes(hosts)
    .map(([deviceType, typeHosts]) => {
      const typeKey = `${location}::${deviceType}`;
      const typeCollapsed = state.collapsedConfigDeviceTypes.has(typeKey);
      const discovered = deviceType === "Discovered";
      return `
        <section class="config-type-group${typeCollapsed ? " collapsed" : ""}${discovered ? " discovered-type-group" : ""}" draggable="true" data-sort-item data-sort-id="${escapeHtml(deviceType)}">
          <h5>
            <button type="button" class="catalog-collapse" data-collapse-config-type="${escapeHtml(typeKey)}" aria-expanded="${typeCollapsed ? "false" : "true"}" aria-label="${typeCollapsed ? "Expand" : "Collapse"} ${escapeHtml(deviceType)}">${typeCollapsed ? "▸" : "▾"}</button>
            <span class="drag-handle" aria-hidden="true">⋮⋮</span>
            ${escapeHtml(deviceType)} (${typeHosts.length})
          </h5>
          <div class="config-type-devices" data-sort-list="hosts" data-sort-location="${escapeHtml(location)}"${typeCollapsed ? " hidden" : ""}>
            ${typeHosts.map(renderConfigDevice).join("")}
          </div>
        </section>
      `;
    })
    .join("");
}

function renderConfigLocationGroup(locationRef, hostsByLoc, depth = 0) {
  const item = locationRef && typeof locationRef === "object" ? locationRef : locationItemByKey(locationRef);
  const locationName = item ? locationKey(item) : String(locationRef || "");
  const displayName = item ? item.name : locationName;
  const subtree = locationSubtreeHosts(locationName, hostsByLoc);
  if (!subtree.length) return "";
  const locationCollapsed = state.collapsedConfigLocations.has(locationName);
  const direct = hostsByLoc.get(locationName) || [];
  const childHtml = item
    ? locationChildren(item.id)
        .map((child) => renderConfigLocationGroup(child, hostsByLoc, depth + 1))
        .join("")
    : "";
  const canDrag = Boolean(item);
  return `
    <section class="config-location-group location-rel-node${depth ? " nested" : ""}${locationCollapsed ? " collapsed" : ""}" style="--location-depth: ${depth}"${canDrag ? ` draggable="true" data-sort-item data-sort-id="${escapeHtml(locationName)}"` : ""} data-sort-location="${escapeHtml(locationName)}">
      <h4>
        <button type="button" class="catalog-collapse" data-collapse-location="${escapeHtml(locationName)}" aria-expanded="${locationCollapsed ? "false" : "true"}" aria-label="${locationCollapsed ? "Expand" : "Collapse"} ${escapeHtml(displayName)}">${locationCollapsed ? "▸" : "▾"}</button>
        ${canDrag ? `<span class="drag-handle" aria-hidden="true">⋮⋮</span>` : ""}
        ${escapeHtml(displayName)} (${subtree.length})
      </h4>
      <div class="config-location-devices" data-sort-list="config-device-types" data-sort-location="${escapeHtml(locationName)}"${locationCollapsed ? " hidden" : ""}>
        ${direct.length ? renderConfigLocationTypeBlocks(locationName, direct) : ""}
        ${
          childHtml
            ? `<div class="config-location-children location-rel-branch" data-sort-list="location-groups" data-sort-parent="${item.id}">${childHtml}</div>`
            : ""
        }
      </div>
    </section>
  `;
}

function renderConfigLocationTree() {
  const hostsByLoc = hostsByLocationName(state.hosts);
  const known = new Set((state.catalogs.locations || []).map((item) => locationKey(item)));
  const roots = locationChildren(null)
    .map((item) => renderConfigLocationGroup(item, hostsByLoc, 0))
    .join("");
  const extras = [...hostsByLoc.keys()]
    .filter((name) => !known.has(name) && !locationItemByKey(name))
    .sort((a, b) => a.localeCompare(b))
    .map((name) => renderConfigLocationGroup(name, hostsByLoc, 0))
    .join("");
  return `<div class="location-rel-tree">${roots}${extras}</div>`;
}

function renderConfig() {
  renderCatalogs();
  fillCatalogDropdowns();
  if (!state.hosts.length) {
    configDeviceList.innerHTML = `<p class="muted">No devices saved yet.</p>`;
    return;
  }
  configDeviceList.dataset.sortList = "location-groups";
  configDeviceList.dataset.sortParent = "";
  configDeviceList.innerHTML = renderConfigLocationTree();
  scheduleLocationRelationAlign(configDeviceList);
}

function discoverIdentityLine(host) {
  const model = host.model || "";
  if (model === "Proxmox container") {
    return `Container ID ${host.source_id || "—"} · Name ${host.name || "—"} · Node ${host.source_node || "—"}`;
  }
  if (model === "Proxmox VM") {
    return `VM ID ${host.source_id || "—"} · Name ${host.name || "—"} · Node ${host.source_node || "—"}`;
  }
  if (host.source_node || host.source_id) {
    return `Node ${host.source_node || "—"} · ID ${host.source_id || "—"} · Name ${host.name || "—"}`;
  }
  return `${host.ip_or_hostname} · ${locationDisplayName(host.location || "No location")} · ${host.device_type || "No device type"}`;
}

function discoverResultKey(host, index) {
  return `${host.ip_or_hostname}::${index}`;
}

function inventoryAddresses() {
  return new Set((state.hosts || []).map((host) => host.ip_or_hostname));
}

function isDiscoverResultVisible(host) {
  if (!host || host.added || host.in_inventory) return false;
  return !inventoryAddresses().has(host.ip_or_hostname);
}

function visibleDiscoverResults() {
  return (state.lastDiscover?.listed || [])
    .map((host, index) => ({ host, index }))
    .filter(({ host }) => isDiscoverResultVisible(host));
}

function renderDiscoverDevice(host, index) {
  return `
    <article class="discover-result-row selectable" data-discover-result="${index}">
      <input type="checkbox" data-discover-select="${index}" ${host.selected ? "checked" : ""} aria-label="Select ${escapeHtml(host.name)}" />
      <div class="discover-result-main">
        <strong>${escapeHtml(host.name)}</strong>
        <div class="muted">${escapeHtml(discoverIdentityLine(host))}</div>
      </div>
      <span class="muted">Click to configure</span>
    </article>
  `;
}

function renderDiscoverResults() {
  const summary = document.getElementById("discover-results-summary");
  const warning = document.getElementById("discover-results-warning");
  const list = document.getElementById("discover-results-list");
  if (!summary || !list || !warning) {
    return;
  }
  const last = state.lastDiscover;
  if (!last) {
    summary.textContent = "Fetch devices to list them here.";
    warning.hidden = true;
    warning.textContent = "";
    list.innerHTML = "";
    const addButton = document.getElementById("discover-add-selected-btn");
    const clearButton = document.getElementById("discover-clear-results-btn");
    if (addButton) addButton.hidden = true;
    if (clearButton) clearButton.hidden = true;
    return;
  }
  const visible = visibleDiscoverResults();
  const selected = visible.filter(({ host }) => host.selected);
  const skipped = (last.skipped || []).length;
  if (visible.length) {
    summary.textContent = `Last fetch found ${visible.length} new device${visible.length === 1 ? "" : "s"}. Select the ones to add, or click a result to configure it first.`;
  } else if (skipped) {
    summary.textContent = "The last fetch found no new devices. Matching devices are already in inventory.";
  } else {
    summary.textContent = "The last fetch did not find any matching devices.";
  }
  warning.hidden = !last.warning;
  warning.textContent = last.warning || "";
  const addButton = document.getElementById("discover-add-selected-btn");
  const clearButton = document.getElementById("discover-clear-results-btn");
  if (addButton) {
    addButton.hidden = visible.length === 0;
    addButton.disabled = selected.length === 0;
    addButton.textContent = selected.length ? `Add selected (${selected.length})` : "Add selected";
  }
  if (clearButton) {
    clearButton.hidden = false;
  }
  list.innerHTML = visible.length
    ? visible.map(({ host, index }) => renderDiscoverDevice(host, index)).join("")
    : `<p class="muted">No new devices to list from the last fetch.</p>`;
}

function locationRelationText(node) {
  return (
    node.querySelector(":scope > h4") ||
    node.querySelector(":scope > h2") ||
    node.querySelector(":scope > .catalog-item .location-tree-label > span:last-child") ||
    node.querySelector(":scope > .catalog-item .location-tree-label input") ||
    node.querySelector(":scope > label span") ||
    node.querySelector(":scope > .location-picker-choice") ||
    node.querySelector(":scope > span")
  );
}

function alignLocationRelationLines(root = document) {
  root.querySelectorAll(".location-rel-branch > .location-rel-node, .location-rel-tree ul > .location-rel-node, .topology-location-tree ul > .topology-location-node").forEach((node) => {
    const text = locationRelationText(node);
    if (!text) return;
    const nodeRect = node.getBoundingClientRect();
    const textRect = text.getBoundingClientRect();
    if (!nodeRect.height || !textRect.height) return;
    const elbow = Math.round(textRect.top + textRect.height / 2 - nodeRect.top + 0.5);
    if (elbow > 0) node.style.setProperty("--location-rel-elbow", `${elbow}px`);
  });
}

function scheduleLocationRelationAlign(root = document) {
  window.requestAnimationFrame(() => alignLocationRelationLines(root));
}

function render() {
  renderDashboard();
  renderDevices();
  renderConfig();
  renderDiscoverResults();
  renderTopology();
  scheduleLocationRelationAlign();
}

function latencyLabel(value) {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return `${number.toFixed(number >= 10 ? 0 : 1)} ms`;
}

function topologyRoleLabel(role) {
  return {
    firewall: "Firewall",
    switch: "Switch",
    access_point: "Access point",
    server: "Server",
    ups: "UPS",
    isp: "ISP backup",
    client: "Client",
  }[role] || "Device";
}

function topologyChildren(nodes, parentId) {
  return nodes
    .filter((node) => (node.parent_id || null) === parentId)
    .sort((a, b) => (a.port || 99) - (b.port || 99) || String(a.name || "").localeCompare(String(b.name || "")));
}

function topologyDepth(node, byId) {
  let depth = 0;
  let current = node;
  const seen = new Set();
  while (current && current.parent_id && byId[current.parent_id] && !seen.has(current.id)) {
    seen.add(current.id);
    current = byId[current.parent_id];
    depth += 1;
  }
  return depth;
}

function topologyIsWirelessClient(node) {
  return Boolean(node && (node.is_wireless || node.connection === "wireless"));
}

function topologyVisibleClientNodes(nodes) {
  if (!state.topologyHideWireless) return nodes;
  return nodes.filter((node) => !topologyIsWirelessClient(node));
}

function topologyPortLine(node) {
  if (topologyIsWirelessClient(node) && node.ssid) return node.ssid;
  if (!node.port) return "";
  const bits = [`P${node.port}`];
  if (node.link_speed) bits.push(node.link_speed);
  return bits.join(" ");
}

function topologyStatusLabel(status) {
  return {
    up: "Up",
    degraded: "Warning",
    down: "Down",
  }[status] || "Unknown";
}

function topologyNodeById(nodeId) {
  return ((state.topology && state.topology.nodes) || []).find((node) => node.id === nodeId) || null;
}

function topologyAncestors(node, byId) {
  const list = [];
  let current = node;
  const seen = new Set();
  while (current && current.parent_id && byId[current.parent_id] && !seen.has(current.id)) {
    seen.add(current.id);
    current = byId[current.parent_id];
    list.push(current);
  }
  return list;
}

function topologyDescendants(node, nodes) {
  const list = [];
  const walk = (parentId) => {
    for (const child of topologyChildren(nodes, parentId)) {
      list.push(child);
      walk(child.id);
    }
  };
  walk(node.id);
  return list;
}

function renderTopologyDependency(node, relation) {
  const status = node.status || "unknown";
  const bits = [relation, topologyRoleLabel(node.role)];
  if (node.ip) bits.push(node.ip);
  if (node.port) bits.push(`P${node.port}`);
  return `
    <li class="topology-explode-dep status-${escapeHtml(status)}">
      <strong>${escapeHtml(node.name || "Device")}</strong>
      <span>${escapeHtml(bits.join(" · "))}</span>
      <span>${escapeHtml(topologyStatusLabel(status))}</span>
    </li>
  `;
}

function closeTopologyExplode() {
  const dialog = document.getElementById("topology-device-dialog");
  state.topologyExplodedId = null;
  if (dialog && dialog.open) dialog.close();
}

function topologyUpstreamLine(node, byId) {
  const parent = node.parent_id ? byId[node.parent_id] : null;
  const parentName = (parent && parent.name) || node.parent_name || "";
  if (!parentName && !node.port) return "";
  const bits = [];
  if (parentName) bits.push(parentName);
  if (node.port) bits.push(`P${node.port}`);
  if (node.link_speed) bits.push(node.link_speed);
  return bits.join(" · ");
}

function renderTopologyExplode() {
  const dialog = document.getElementById("topology-device-dialog");
  if (!dialog || !state.topologyExplodedId) return;
  const nodes = (state.topology && state.topology.nodes) || [];
  const node = topologyNodeById(state.topologyExplodedId);
  if (!node) {
    closeTopologyExplode();
    return;
  }
  const byId = Object.fromEntries(nodes.map((item) => [item.id, item]));
  const ancestors = topologyAncestors(node, byId);
  const descendants = topologyDescendants(node, nodes);
  const title = document.getElementById("topology-explode-title");
  const upstream = document.getElementById("topology-explode-upstream");
  const image = document.getElementById("topology-explode-image");
  const meta = document.getElementById("topology-explode-meta");
  const status = document.getElementById("topology-explode-status");
  const deps = document.getElementById("topology-explode-deps");
  const upstreamLine = topologyUpstreamLine(node, byId);
  if (upstream) {
    upstream.hidden = !upstreamLine;
    upstream.textContent = upstreamLine;
  }
  if (title) title.textContent = node.name || "Device";
  if (image) {
    const host = (state.hosts || []).find((item) => Number(item.id) === Number(node.host_id));
    image.src = (host && host.icon) || node.image || "/static/devices/server.svg";
    image.alt = node.name || "Device";
  }
  if (meta) {
    meta.innerHTML = [topologyRoleLabel(node.role), node.ip, node.location ? renderLocationPathTree(node.location) : "", latencyLabel(node.latency_ms)]
      .filter(Boolean)
      .join(" · ");
  }
  if (status) {
    status.className = `topology-explode-status status-${node.status || "unknown"}`;
    status.textContent = topologyStatusLabel(node.status);
  }
  if (deps) {
    const rows = [
      ...ancestors.map((item) => renderTopologyDependency(item, "Depends on")),
      ...descendants.map((item) => renderTopologyDependency(item, "Used by")),
    ];
    deps.innerHTML = rows.length ? rows.join("") : `<li class="muted">No dependencies.</li>`;
  }
  if (!dialog.open) dialog.showModal();
  scheduleLocationRelationAlign(dialog);
}

function openTopologyExplode(nodeId) {
  state.topologyExplodedId = nodeId;
  renderTopologyExplode();
}

function renderTopologyCard(node) {
  const portLine = topologyPortLine(node);
  const host = (state.hosts || []).find((item) => Number(item.id) === Number(node.host_id));
  const iconSrc = (host && host.icon) || node.image || "";
  const icon = iconSrc
    ? `<img class="topology-node-icon" src="${escapeHtml(iconSrc)}" alt="" />`
    : "";
  return `
    <article class="topology-node status-${escapeHtml(node.status || "unknown")}" data-node-id="${escapeHtml(node.id)}" data-parent-id="${escapeHtml(node.parent_id || "")}" data-port="${escapeHtml(node.port || "")}" data-wireless="${topologyIsWirelessClient(node) ? "true" : "false"}" data-connection="${escapeHtml(node.connection || "")}" role="button" tabindex="0" aria-label="${escapeHtml(node.name || "Device")}">
      ${portLine ? `<p class="topology-port">${escapeHtml(portLine)}</p>` : ""}
      ${icon}
      <p class="topology-role">${escapeHtml(topologyRoleLabel(node.role))}</p>
      <h3>${escapeHtml(node.name || "Device")}</h3>
      <p class="muted">${escapeHtml(node.ip || "")}</p>
      <p class="topology-latency">${escapeHtml(latencyLabel(node.latency_ms))}</p>
    </article>
  `;
}

function topologyIsVertical() {
  return state.topologyOrientation === "vertical";
}

function topologyCardPoint(card, edge, offset = 0) {
  const canvas = card.closest(".topology-canvas");
  if (!canvas) return null;
  const rect = card.getBoundingClientRect();
  const canvasRect = canvas.getBoundingClientRect();
  if (edge === "top" || edge === "bottom") {
    const x = rect.left - canvasRect.left + rect.width / 2 + offset;
    return {
      x,
      y: (edge === "top" ? rect.top : rect.bottom) - canvasRect.top,
    };
  }
  const y = rect.top - canvasRect.top + rect.height / 2 + offset;
  if (edge === "left") {
    return { x: rect.left - canvasRect.left, y };
  }
  return { x: rect.right - canvasRect.left, y };
}

function drawTopologyLines() {
  const map = document.getElementById("topology-map");
  const canvas = map && map.querySelector(".topology-canvas");
  const svg = map && map.querySelector(".topology-lines");
  if (!canvas || !svg || !topologyPaneVisible()) return;
  const width = Math.max(canvas.scrollWidth, canvas.clientWidth);
  const height = Math.max(canvas.scrollHeight, canvas.clientHeight);
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("width", String(width));
  svg.setAttribute("height", String(height));
  const nodes = (state.topology && state.topology.nodes) || [];
  const childrenByParent = {};
  for (const node of nodes) {
    if (!node.parent_id) continue;
    if (!childrenByParent[node.parent_id]) childrenByParent[node.parent_id] = [];
    childrenByParent[node.parent_id].push(node);
  }
  const parts = [];
  for (const node of nodes) {
    if (!node.parent_id) continue;
    const child = canvas.querySelector(`[data-node-id="${CSS.escape(node.id)}"]`);
    const parent = canvas.querySelector(`[data-node-id="${CSS.escape(node.parent_id)}"]`);
    if (!child || !parent) continue;
    const siblings = (childrenByParent[node.parent_id] || []).slice().sort((a, b) => (a.port || 99) - (b.port || 99));
    const index = Math.max(0, siblings.findIndex((item) => item.id === node.id));
    const spread = siblings.length > 1 ? (index - (siblings.length - 1) / 2) * 10 : 0;
    if (topologyIsVertical()) {
      const start = topologyCardPoint(parent, "bottom", spread);
      const end = topologyCardPoint(child, "top");
      if (!start || !end) continue;
      const midY = start.y + Math.max(36, (end.y - start.y) / 2);
      parts.push(`<path class="topology-line" d="M ${start.x} ${start.y} C ${start.x} ${midY}, ${end.x} ${midY}, ${end.x} ${end.y}" />`);
      continue;
    }
    const start = topologyCardPoint(parent, "right", spread);
    const end = topologyCardPoint(child, "left");
    if (!start || !end) continue;
    const midX = start.x + Math.max(36, (end.x - start.x) / 2);
    parts.push(`<path class="topology-line" d="M ${start.x} ${start.y} C ${midX} ${start.y}, ${midX} ${end.y}, ${end.x} ${end.y}" />`);
  }
  svg.innerHTML = parts.join("");
}

function topologyLocationName(node) {
  return String(node.location || "").trim() || "Unassigned";
}

function topologyLocationChoices() {
  const names = (state.catalogs.locations || []).map((item) => locationKey(item)).filter(Boolean);
  const seen = new Set(names);
  for (const node of (state.topology && state.topology.nodes) || []) {
    const location = canonicalLocationKey(topologyLocationName(node));
    if (!seen.has(location)) {
      seen.add(location);
      names.push(location);
    }
  }
  return names;
}

function selectedTopologyLocations() {
  const choices = topologyLocationChoices();
  if (!state.topologyLocations) return new Set(choices);
  return new Set([...state.topologyLocations].filter((location) => choices.includes(location)));
}

function topologyLocationBranchKeys(location) {
  const keys = [canonicalLocationKey(location)];
  const item = locationItemByKey(location);
  if (!item) return keys;
  const byId = locationByIdMap();
  for (const id of locationDescendantIds(item.id)) {
    const child = byId[id];
    if (child) keys.push(locationKey(child));
  }
  return keys;
}

function topologyVisibleNodes(allNodes, selected) {
  const byId = Object.fromEntries(allNodes.map((node) => [node.id, node]));
  const visibleIds = new Set();
  for (const node of allNodes) {
    if (!selected.has(canonicalLocationKey(topologyLocationName(node)))) continue;
    visibleIds.add(node.id);
    let current = node;
    const seen = new Set();
    while (current && current.parent_id && byId[current.parent_id] && !seen.has(current.id)) {
      seen.add(current.id);
      current = byId[current.parent_id];
      visibleIds.add(current.id);
    }
  }
  return allNodes.filter((node) => visibleIds.has(node.id));
}

function topologyDeviceTypeName(node) {
  if (node && node.device_type) return String(node.device_type).trim();
  const host = (state.hosts || []).find((item) => Number(item.id) === Number(node && node.host_id));
  if (host && host.device_type) return String(host.device_type).trim();
  const roleMap = {
    firewall: "Firewall",
    switch: "Switch",
    access_point: "Access Point",
    server: "Server",
    ups: "UPS",
    isp: "ISP Circuit",
    client: "Client",
  };
  return roleMap[node && node.role] || "Other";
}

function topologyDeviceTypeChoices() {
  const names = visibleDeviceTypes().map((item) => item.name).filter(Boolean);
  const seen = new Set(names);
  for (const node of (state.topology && state.topology.nodes) || []) {
    const deviceType = topologyDeviceTypeName(node);
    if (deviceType && !seen.has(deviceType)) {
      seen.add(deviceType);
      names.push(deviceType);
    }
  }
  return names;
}

function selectedTopologyDeviceTypes() {
  const choices = topologyDeviceTypeChoices();
  if (!state.topologyDeviceTypes) return new Set(choices);
  return new Set([...state.topologyDeviceTypes].filter((deviceType) => choices.includes(deviceType)));
}

function topologyVisibleDeviceNodes(nodes, selectedTypes) {
  return nodes.filter((node) => selectedTypes.has(topologyDeviceTypeName(node)));
}

function renderTopologyDeviceFilter() {
  const button = document.getElementById("topology-device-btn");
  const menu = document.getElementById("topology-device-menu");
  if (!button || !menu) return;
  const choices = topologyDeviceTypeChoices();
  const selected = selectedTopologyDeviceTypes();
  button.setAttribute("aria-expanded", state.topologyDeviceMenuOpen ? "true" : "false");
  button.classList.toggle("active", state.topologyDeviceMenuOpen || (choices.length > 0 && selected.size !== choices.length));
  menu.hidden = !state.topologyDeviceMenuOpen;
  if (!choices.length) {
    menu.innerHTML = `<p class="muted">No device types yet.</p>`;
    return;
  }
  menu.innerHTML = choices
    .map(
      (deviceType) => `
        <label>
          <input type="checkbox" data-topology-device-type="${escapeHtml(deviceType)}" ${selected.has(deviceType) ? "checked" : ""} />
          <span>${escapeHtml(deviceType)}</span>
        </label>
      `
    )
    .join("");
}

function setTopologyDeviceMenuOpen(open) {
  state.topologyDeviceMenuOpen = Boolean(open);
  if (state.topologyDeviceMenuOpen) state.topologyLocationMenuOpen = false;
  renderTopologyLocationFilter();
  renderTopologyDeviceFilter();
  window.requestAnimationFrame(drawTopologyLines);
}

function topologyLocationDisplayName(location) {
  const item = locationItemByKey(location);
  return item ? item.name : location;
}

function renderTopologyLocationCheckbox(location, selected) {
  return `
    <label>
      <input type="checkbox" data-topology-location="${escapeHtml(location)}" ${selected.has(location) ? "checked" : ""} />
      <span>${escapeHtml(topologyLocationDisplayName(location))}</span>
    </label>
  `;
}

function renderTopologyLocationTreeNodes(parentId, selected, choiceSet) {
  return locationChildren(parentId)
    .filter((item) => choiceSet.has(locationKey(item)))
    .map((item) => {
      const key = locationKey(item);
      const childHtml = renderTopologyLocationTreeNodes(item.id, selected, choiceSet);
      return `
        <li class="topology-location-node">
          ${renderTopologyLocationCheckbox(key, selected)}
          ${childHtml ? `<ul>${childHtml}</ul>` : ""}
        </li>
      `;
    })
    .join("");
}

function renderTopologyLocationFilter() {
  const button = document.getElementById("topology-location-btn");
  const menu = document.getElementById("topology-location-menu");
  if (!button || !menu) return;
  const choices = topologyLocationChoices();
  const selected = selectedTopologyLocations();
  button.setAttribute("aria-expanded", state.topologyLocationMenuOpen ? "true" : "false");
  button.classList.toggle("active", state.topologyLocationMenuOpen || (choices.length > 0 && selected.size !== choices.length));
  menu.hidden = !state.topologyLocationMenuOpen;
  if (!choices.length) {
    menu.innerHTML = `<p class="muted">No locations yet.</p>`;
    return;
  }
  const choiceSet = new Set(choices);
  const catalogKeys = new Set((state.catalogs.locations || []).map((item) => locationKey(item)));
  const extras = choices.filter((location) => !catalogKeys.has(location));
  const tree = renderTopologyLocationTreeNodes(null, selected, choiceSet);
  const extraHtml = extras
    .map(
      (location) => `
        <li class="topology-location-node">
          ${renderTopologyLocationCheckbox(location, selected)}
        </li>
      `
    )
    .join("");
  menu.innerHTML = `<ul class="topology-location-tree">${tree}${extraHtml}</ul>`;
  if (!menu.hidden) scheduleLocationRelationAlign(menu);
}

function setTopologyLocationMenuOpen(open) {
  state.topologyLocationMenuOpen = Boolean(open);
  if (state.topologyLocationMenuOpen) state.topologyDeviceMenuOpen = false;
  renderTopologyLocationFilter();
  renderTopologyDeviceFilter();
  window.requestAnimationFrame(drawTopologyLines);
}

function syncTopologyOrientationControls() {
  const button = document.getElementById("topology-orientation-btn");
  const intro = document.getElementById("topology-intro");
  const vertical = topologyIsVertical();
  if (button) {
    button.textContent = vertical ? "Horizontal" : "Vertical";
    button.setAttribute("aria-pressed", vertical ? "true" : "false");
    button.setAttribute(
      "aria-label",
      vertical ? "Show the network map horizontally" : "Show the network map vertically"
    );
  }
  if (intro) {
    intro.textContent = vertical
      ? "Network map from top to bottom: firewall, then switches, then access points, servers, and clients. Each square shows the port, speed, role, name, IP address, and latency."
      : "Network map from left to right: firewall, then switches, then access points, servers, and clients. Each square shows the port, speed, role, name, IP address, and latency.";
  }
}

function syncTopologyWirelessControl() {
  const button = document.getElementById("topology-wireless-btn");
  if (!button) return;
  const hidden = Boolean(state.topologyHideWireless);
  button.textContent = hidden ? "Show wireless clients" : "Hide wireless clients";
  button.classList.toggle("active", hidden);
  button.setAttribute("aria-pressed", hidden ? "true" : "false");
  button.setAttribute(
    "aria-label",
    hidden ? "Show wireless clients on the topology map" : "Hide wireless clients on the topology map"
  );
}

function setTopologyHideWireless(hidden) {
  state.topologyHideWireless = Boolean(hidden);
  renderTopology();
}

function setTopologyOrientation(orientation) {
  state.topologyOrientation = orientation === "vertical" ? "vertical" : "horizontal";
  renderTopology();
}

function renderTopology() {
  const map = document.getElementById("topology-map");
  const status = document.getElementById("topology-status");
  if (!map) return;
  syncTopologyOrientationControls();
  syncTopologyWirelessControl();
  renderTopologyLocationFilter();
  renderTopologyDeviceFilter();
  const topology = state.topology || { nodes: [], error: "" };
  const selected = selectedTopologyLocations();
  const selectedTypes = selectedTopologyDeviceTypes();
  const clientNodes = topologyVisibleClientNodes(topology.nodes || []);
  const nodes = topologyVisibleDeviceNodes(topologyVisibleNodes(clientNodes, selected), selectedTypes);
  if (status) {
    status.hidden = !topology.error;
    status.textContent = topology.error || "";
  }
  if (state.topologyExplodedId && !nodes.some((node) => node.id === state.topologyExplodedId)) {
    closeTopologyExplode();
  }
  if (!(topology.nodes || []).length) {
    map.innerHTML = `<p class="muted">No firewall, switch, access point, server, or client connections to show yet.</p>`;
    closeTopologyExplode();
    return;
  }
  if (!nodes.length) {
    map.innerHTML = `<p class="muted">No devices match the selected locations and device types.</p>`;
    if (state.topologyExplodedId) renderTopologyExplode();
    return;
  }
  const byId = Object.fromEntries(nodes.map((node) => [node.id, node]));
  const layers = [];
  for (const node of nodes) {
    const depth = topologyDepth(node, byId);
    if (!layers[depth]) layers[depth] = [];
    layers[depth].push(node);
  }
  for (const layer of layers) {
    layer.sort((a, b) => (a.port || 0) - (b.port || 0) || String(a.name || "").localeCompare(String(b.name || "")));
  }
  map.innerHTML = `
    <div class="topology-canvas${topologyIsVertical() ? " vertical" : ""}">
      <svg class="topology-lines" aria-hidden="true"></svg>
      ${layers
        .map((layer) => `<div class="topology-layer">${layer.map((node) => renderTopologyCard(node)).join("")}</div>`)
        .join("")}
    </div>
  `;
  window.requestAnimationFrame(drawTopologyLines);
  scheduleLocationRelationAlign();
  if (state.topologyExplodedId) renderTopologyExplode();
}

function methodRow(method = { type: "ssh", target: "", label: "", poll_interval_seconds: 60 }) {
  const types = state.meta.connection_types.length
    ? state.meta.connection_types
    : ["ssh", "https", "http", "proxmox", "rdp", "vnc", "smb", "ping", "other"];
  const options = types
    .map(
      (type) =>
        `<option value="${escapeHtml(type)}" ${type === method.type ? "selected" : ""}>${escapeHtml(type)}</option>`
    )
    .join("");
  const row = document.createElement("div");
  row.className = "method-row";
  row.innerHTML = `
    <select class="method-type">${options}</select>
    <input class="method-target" placeholder="${method.type === "ping" ? "address, e.g. 192.168.1.10 or 192.168.1.10:22" : "target, e.g. 192.168.1.10 or https://pve:8006"}" value="${escapeHtml(method.target || "")}" />
    <input class="method-label" placeholder="label (optional)" value="${escapeHtml(method.label || "")}" />
    <input class="method-poll" type="number" min="1" max="86400" value="${escapeHtml(method.poll_interval_seconds || 60)}" title="time in seconds" placeholder="seconds" />
    <button type="button" class="icon-btn" data-remove-method aria-label="Remove method">×</button>
  `;
  return row;
}

function bindMethodList(list, ipFieldId) {
  list.addEventListener("click", (event) => {
    if (event.target.matches("[data-remove-method]")) {
      event.target.closest(".method-row").remove();
    }
  });
  list.addEventListener("change", (event) => {
    if (!event.target.matches(".method-type")) return;
    const row = event.target.closest(".method-row");
    const target = row.querySelector(".method-target");
    const label = row.querySelector(".method-label");
    if (event.target.value === "ping") {
      target.placeholder = "address, e.g. 192.168.1.10 or 192.168.1.10:22";
      if (!target.value.trim()) {
        target.value = document.getElementById(ipFieldId).value.trim();
      }
      if (!label.value.trim()) {
        label.value = "Ping";
      }
    }
  });
}

function readMethods(list) {
  return [...list.querySelectorAll(".method-row")]
    .map((row) => ({
      type: row.querySelector(".method-type").value,
      target: row.querySelector(".method-target").value.trim(),
      label: row.querySelector(".method-label").value.trim() || null,
      poll_interval_seconds: Number(row.querySelector(".method-poll").value) || 60,
    }))
    .filter((method) => method.target);
}

function setAddDeviceFormVisible(visible) {
  configForm.hidden = !visible;
  const button = document.getElementById("add-device-btn");
  if (button) button.setAttribute("aria-expanded", visible ? "true" : "false");
}

function resetConfigForm() {
  configForm.reset();
  document.getElementById("config-error").hidden = true;
  configMethodsList.innerHTML = "";
  configMethodsList.appendChild(methodRow({ type: "ping", target: "", label: "Ping", poll_interval_seconds: 60 }));
  fillCatalogDropdowns();
}

function openDialog(host = null, options = {}) {
  const configuring = options.discoverIndex != null;
  state.discoverConfigureIndex = configuring ? options.discoverIndex : null;
  document.getElementById("dialog-title").textContent = configuring
    ? "Configure device"
    : host
      ? "Edit host"
      : "Add host";
  document.getElementById("host-id").value = host?.id || "";
  document.getElementById("discover-result-index").value = configuring ? String(options.discoverIndex) : "";
  document.getElementById("field-name").value = host?.name || "";
  document.getElementById("field-ip").value = host?.ip_or_hostname || "";
  fillCatalogDropdowns({
    location: host?.location || "",
    device_type: host?.device_type || "",
  });
  document.getElementById("field-location").value = host?.location || "";
  document.getElementById("field-device-type").value = host?.device_type || "";
  document.getElementById("field-model").value = host?.model || "";
  document.getElementById("field-tags").value = (host?.tags || []).join(", ");
  document.getElementById("delete-host-btn").hidden = !host || configuring;
  document.getElementById("form-error").hidden = true;
  const saveButton = form.querySelector('button[type="submit"]');
  if (saveButton) {
    saveButton.textContent = configuring ? "Save configuration" : "Save";
  }
  methodsList.innerHTML = "";
  const methods = host?.connection_methods?.length
    ? host.connection_methods
    : [{ type: configuring ? "ping" : "ssh", target: host?.ip_or_hostname || "", label: configuring ? "Ping" : "SSH" }];
  methods.forEach((method) => methodsList.appendChild(methodRow(method)));
  dialog.showModal();
}

function readForm() {
  return {
    name: document.getElementById("field-name").value.trim(),
    ip_or_hostname: document.getElementById("field-ip").value.trim(),
    location: document.getElementById("field-location").value.trim(),
    device_type: document.getElementById("field-device-type").value.trim(),
    model: document.getElementById("field-model").value.trim(),
    tags: document
      .getElementById("field-tags")
      .value.split(",")
      .map((tag) => tag.trim())
      .filter(Boolean),
    connection_methods: readMethods(methodsList),
  };
}

function readConfigForm() {
  return {
    name: document.getElementById("config-name").value.trim(),
    ip_or_hostname: document.getElementById("config-ip").value.trim(),
    location: document.getElementById("config-location").value.trim(),
    device_type: document.getElementById("config-device-type").value.trim(),
    model: document.getElementById("config-model").value.trim(),
    tags: document
      .getElementById("config-tags")
      .value.split(",")
      .map((tag) => tag.trim())
      .filter(Boolean),
    connection_methods: readMethods(configMethodsList),
  };
}

let iconPollInFlight = null;

async function pollUnifiIcons() {
  if (iconPollInFlight) return iconPollInFlight;
  iconPollInFlight = api("/api/icons/poll", { method: "POST" })
    .catch(() => ({ status: "ok", changed: false }))
    .finally(() => {
      iconPollInFlight = null;
    });
  return iconPollInFlight;
}

function hostIconSignature(hosts) {
  return (hosts || [])
    .map((host) => `${host.id}:${host.icon || ""}`)
    .sort()
    .join("|");
}

function startBackgroundIconPoll() {
  const before = hostIconSignature(state.hosts);
  pollUnifiIcons()
    .then(async (result) => {
      if (document.body.classList.contains("logged-out")) return null;
      const hosts = await api("/api/hosts");
      if ((result && result.changed) || hostIconSignature(hosts) !== before) {
        return refresh();
      }
      return null;
    })
    .catch(() => {});
}

async function refresh() {
  if (!isAdmin()) {
    const [hosts, meta, catalogs] = await Promise.all([
      api("/api/hosts"),
      api("/api/meta"),
      api("/api/catalogs"),
    ]);
    state.hosts = hosts;
    state.meta = meta;
    state.catalogs = catalogs;
    migrateSavedLocationKeys();
    if (topologyPaneVisible()) {
      state.topology = await api("/api/topology");
    }
    render();
    return;
  }
  const requests = [
    api("/api/hosts"),
    api("/api/meta"),
    api("/api/catalogs"),
    api("/api/controller"),
    api("/api/discovery/settings"),
    api("/api/integrations"),
  ];
  if (topologyPaneVisible()) {
    requests.push(api("/api/topology"));
  }
  const [hosts, meta, catalogs, controller, discovery, integrations, topology] = await Promise.all(requests);
  state.hosts = hosts;
  state.meta = meta;
  state.catalogs = catalogs;
  migrateSavedLocationKeys();
  state.controller = controller;
  state.discovery = discovery;
  state.integrations = integrations;
  if (topology) state.topology = topology;
  if (dragSession) {
    renderDashboard();
    renderDevices();
    return;
  }
  render();
  if (state.view === "config" && state.configView === "integrations" && integrationForm.hidden) {
    renderIntegrationList();
  }
  if (state.view === "config" && state.configView === "discover") {
    fillDiscoverSources();
  }
}

async function checkHost(id) {
  await api(`/api/hosts/${id}/check`, { method: "POST" });
  await refresh();
}

async function handleHostAction(event) {
  const locationButton = event.target.closest("button[data-collapse-devices-location]");
  if (locationButton) {
    const location = locationButton.dataset.collapseDevicesLocation;
    if (state.collapsedDevicesLocations.has(location)) state.collapsedDevicesLocations.delete(location);
    else state.collapsedDevicesLocations.add(location);
    renderDevices();
    return;
  }
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const action = button.dataset.action;
  if (action === "toggle-device-type") {
    const key = button.dataset.typeKey;
    if (state.devicesView === "detail") {
      state.devicesView = "summary";
    }
    if (state.expandedDeviceTypes.has(key)) state.expandedDeviceTypes.delete(key);
    else state.expandedDeviceTypes.add(key);
    renderDevices();
    return;
  }
  const host = state.hosts.find((item) => String(item.id) === button.dataset.id);
  if (!host) return;
  try {
    if (action === "edit") {
      openDialog(host);
    } else if (action === "copy-ip") {
      await copyText(host.ip_or_hostname);
    } else if (action === "delete") {
      if (!window.confirm(`Delete ${host.name}?`)) return;
      await api(`/api/hosts/${host.id}`, { method: "DELETE" });
      await refresh();
      showToast("Host deleted");
    } else if (action === "check") {
      button.disabled = true;
      await checkHost(host.id);
    } else if (action === "copy-method") {
      const method = host.connection_methods[Number(button.dataset.index)];
      const href = connectionHref(method);
      if (!href) return;
      await copyText(href);
      showToast(`Copied ${method.label || method.type} target`);
    } else if (action === "connect") {
      const method = host.connection_methods[Number(button.dataset.index)];
      if ((method.type || "").toLowerCase() === "ping") {
        button.disabled = true;
        const result = await api(`/api/hosts/${host.id}/tcp-ping`, {
          method: "POST",
          body: JSON.stringify({ target: method.target || host.ip_or_hostname }),
        });
        await refresh();
        const latency = result.latency_ms == null ? "" : ` · ${Math.round(result.latency_ms)} ms`;
        showToast(`TCP ping ${result.status}${latency}`);
        return;
      }
      const href = connectionHref(method);
      if (!href) return;
      if (isOpenable(href) && (href.startsWith("http://") || href.startsWith("https://"))) {
        window.open(href, "_blank", "noopener");
      } else {
        await copyText(href);
        showToast(`Copied ${method.label || method.type} target`);
      }
    }
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
  }
}

board.addEventListener("click", handleHostAction);
configDeviceList.addEventListener("click", handleHostAction);

document.querySelectorAll(".menu-btn[data-view]").forEach((button) => {
  button.addEventListener("click", () => setView(button.dataset.view));
});
const topologyLocationBtn = document.getElementById("topology-location-btn");
const topologyLocationMenu = document.getElementById("topology-location-menu");
const topologyDeviceBtn = document.getElementById("topology-device-btn");
const topologyDeviceMenu = document.getElementById("topology-device-menu");
const topologyOrientationBtn = document.getElementById("topology-orientation-btn");
const topologyWirelessBtn = document.getElementById("topology-wireless-btn");
if (topologyLocationBtn) {
  topologyLocationBtn.addEventListener("click", (event) => {
    event.stopPropagation();
    setTopologyLocationMenuOpen(!state.topologyLocationMenuOpen);
  });
}
if (topologyDeviceBtn) {
  topologyDeviceBtn.addEventListener("click", (event) => {
    event.stopPropagation();
    setTopologyDeviceMenuOpen(!state.topologyDeviceMenuOpen);
  });
}
if (topologyOrientationBtn) {
  topologyOrientationBtn.addEventListener("click", (event) => {
    event.stopPropagation();
    setTopologyOrientation(topologyIsVertical() ? "horizontal" : "vertical");
  });
}
if (topologyWirelessBtn) {
  topologyWirelessBtn.addEventListener("click", (event) => {
    event.stopPropagation();
    setTopologyHideWireless(!state.topologyHideWireless);
  });
}
if (topologyDeviceMenu) {
  topologyDeviceMenu.addEventListener("click", (event) => {
    event.stopPropagation();
  });
  topologyDeviceMenu.addEventListener("change", (event) => {
    const input = event.target.closest("input[data-topology-device-type]");
    if (!input) return;
    const selected = selectedTopologyDeviceTypes();
    if (input.checked) selected.add(input.dataset.topologyDeviceType);
    else selected.delete(input.dataset.topologyDeviceType);
    state.topologyDeviceTypes = selected;
    renderTopology();
  });
}
if (topologyLocationMenu) {
  topologyLocationMenu.addEventListener("click", (event) => {
    event.stopPropagation();
  });
  topologyLocationMenu.addEventListener("change", (event) => {
    const input = event.target.closest("input[data-topology-location]");
    if (!input) return;
    const selected = selectedTopologyLocations();
    const branch = topologyLocationBranchKeys(input.dataset.topologyLocation);
    if (input.checked) {
      for (const location of branch) selected.add(location);
    } else {
      for (const location of branch) selected.delete(location);
    }
    state.topologyLocations = selected;
    renderTopology();
  });
}
document.addEventListener("click", (event) => {
  const pickerBtn = event.target.closest(".location-picker-btn");
  if (pickerBtn) {
    event.stopPropagation();
    toggleLocationPicker(pickerBtn.closest(".location-picker"));
    return;
  }
  const choice = event.target.closest("[data-location-pick]");
  if (choice) {
    event.stopPropagation();
    applyLocationPick(choice);
    return;
  }
  closeLocationPickers();
  if (state.topologyLocationMenuOpen) setTopologyLocationMenuOpen(false);
  if (state.topologyDeviceMenuOpen) setTopologyDeviceMenuOpen(false);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closeLocationPickers();
    if (state.topologyLocationMenuOpen) setTopologyLocationMenuOpen(false);
    if (state.topologyDeviceMenuOpen) setTopologyDeviceMenuOpen(false);
  }
});
const topologyMap = document.getElementById("topology-map");
if (topologyMap) {
  topologyMap.addEventListener("click", (event) => {
    const card = event.target.closest(".topology-node");
    if (!card) return;
    openTopologyExplode(card.dataset.nodeId);
  });
  topologyMap.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    const card = event.target.closest(".topology-node");
    if (!card) return;
    event.preventDefault();
    openTopologyExplode(card.dataset.nodeId);
  });
}
const topologyExplodeDialog = document.getElementById("topology-device-dialog");
const topologyExplodeClose = document.getElementById("topology-explode-close");
if (topologyExplodeClose) {
  topologyExplodeClose.addEventListener("click", () => closeTopologyExplode());
}
if (topologyExplodeDialog) {
  topologyExplodeDialog.addEventListener("close", () => {
    state.topologyExplodedId = null;
  });
  topologyExplodeDialog.addEventListener("click", (event) => {
    if (event.target === topologyExplodeDialog) closeTopologyExplode();
  });
}
document.querySelectorAll("[data-config-view]").forEach((button) => {
  button.addEventListener("click", () => setConfigView(button.dataset.configView));
});

function editedCatalogNames(selector) {
  return [...document.querySelectorAll(selector)].map((input) => ({
    id: Number(input.dataset.editId),
    name: input.value.trim(),
  }));
}

function assertUniqueCatalogNames(entries, label) {
  const seen = new Set();
  for (const entry of entries) {
    if (!entry.name) throw new Error(`${label} name is required`);
    const key = entry.name.toLowerCase();
    if (seen.has(key)) throw new Error("That option already exists");
    seen.add(key);
  }
}

async function saveDeviceTypeGroupEdits() {
  const entries = editedCatalogNames("[data-edit-group-name]");
  assertUniqueCatalogNames(entries, "Group");
  const current = new Map(visibleDeviceTypeGroups().map((item) => [item.id, item.name]));
  for (const entry of entries) {
    const previous = current.get(entry.id);
    if (!previous || previous === entry.name) continue;
    await api(`/api/catalogs/device-type-groups/${entry.id}`, {
      method: "PUT",
      body: JSON.stringify({ name: entry.name }),
    });
    if (state.collapsedConfigGroups.has(previous)) {
      state.collapsedConfigGroups.delete(previous);
      state.collapsedConfigGroups.add(entry.name);
    }
  }
  state.editingDeviceTypeGroups = false;
  await refresh();
  showToast("Device type groups saved");
}

async function saveDeviceTypeEdits() {
  const entries = editedCatalogNames("[data-edit-device-type-name]");
  assertUniqueCatalogNames(entries, "Device type");
  const current = new Map(visibleDeviceTypes().map((item) => [item.id, item.name]));
  for (const entry of entries) {
    const previous = current.get(entry.id);
    if (!previous || previous === entry.name) continue;
    await api(`/api/catalogs/device-types/${entry.id}`, {
      method: "PUT",
      body: JSON.stringify({ name: entry.name }),
    });
  }
  state.editingDeviceTypes = false;
  await refresh();
  showToast("Device types saved");
}

function assertUniqueLocationSiblingNames(entries) {
  const namesById = new Map(entries.map((entry) => [entry.id, entry.name]));
  const seenByParent = new Map();
  for (const item of state.catalogs.locations || []) {
    const name = namesById.get(item.id) || item.name;
    if (!name) throw new Error("Location name is required");
    const parentKey = String(item.parent_id || 0);
    if (!seenByParent.has(parentKey)) seenByParent.set(parentKey, new Set());
    const seen = seenByParent.get(parentKey);
    const key = name.toLowerCase();
    if (seen.has(key)) throw new Error("That option already exists");
    seen.add(key);
  }
}

async function saveLocationEdits() {
  const entries = editedCatalogNames("[data-edit-location-name]");
  assertUniqueLocationSiblingNames(entries);
  const current = new Map((state.catalogs.locations || []).map((item) => [item.id, item.name]));
  const changed = entries.filter((entry) => current.get(entry.id) !== entry.name);
  for (const entry of changed) {
    await api(`/api/catalogs/locations/${entry.id}`, {
      method: "PUT",
      body: JSON.stringify({ name: `__renaming_${entry.id}` }),
    });
  }
  for (const entry of changed) {
    await api(`/api/catalogs/locations/${entry.id}`, {
      method: "PUT",
      body: JSON.stringify({ name: entry.name }),
    });
  }
  state.editingLocations = false;
  state.locationEditDrafts = {};
  await refresh();
  showToast("Locations saved");
}

document.getElementById("edit-locations-btn")?.addEventListener("click", async () => {
  if (!state.editingLocations) {
    state.editingLocations = true;
    state.collapsedConfigLocationTree.clear();
    renderLocationTree();
    document.querySelector("[data-edit-location-name]")?.focus();
    return;
  }
  try {
    await saveLocationEdits();
  } catch (error) {
    showToast(error.message);
  }
});

document.getElementById("edit-device-type-groups-btn")?.addEventListener("click", async () => {
  if (!state.editingDeviceTypeGroups) {
    state.editingDeviceTypeGroups = true;
    renderCatalogs();
    document.querySelector("[data-edit-group-name]")?.focus();
    return;
  }
  try {
    await saveDeviceTypeGroupEdits();
  } catch (error) {
    showToast(error.message);
  }
});

document.getElementById("edit-device-types-btn")?.addEventListener("click", async () => {
  if (!state.editingDeviceTypes) {
    state.editingDeviceTypes = true;
    renderCatalogs();
    document.querySelector("[data-edit-device-type-name]")?.focus();
    return;
  }
  try {
    await saveDeviceTypeEdits();
  } catch (error) {
    showToast(error.message);
  }
});
document.querySelectorAll(".catalog-form").forEach((catalogForm) => {
  catalogForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const key = catalogForm.dataset.catalog;
    const input = catalogForm.querySelector("input[name='name']");
    const group = catalogForm.querySelector("select[name='group']");
    try {
      await api(`/api/catalogs/${key}`, {
        method: "POST",
        body: JSON.stringify({
          name: input.value.trim(),
          group: group ? group.value.trim() : "",
          parent_id: null,
        }),
      });
      catalogForm.reset();
      await refresh();
      showToast("Option saved");
    } catch (error) {
      showToast(error.message);
    }
  });
});
let dragSession = null;

function sortListFor(item) {
  return item.parentElement?.closest("[data-sort-list]") || item.parentElement;
}

function sortItemsIn(list) {
  return [...list.children].filter((child) => child.matches("[data-sort-item]"));
}

function catalogIdsForGroupOrder(items) {
  const groups = state.catalogs.device_type_groups || [];
  return items.map((item) => {
    const raw = item.dataset.sortId;
    if (/^\d+$/.test(raw || "")) return Number(raw);
    const match = groups.find((entry) => entry.name === raw);
    return match ? match.id : null;
  });
}

async function persistSort(list) {
  const kind = list.dataset.sortList;
  const items = sortItemsIn(list);
  if (!kind || !items.length) {
    throw new Error("Nothing to reorder");
  }
  if (kind === "hosts" || kind === "config-device-types") {
    const locationGroup = list.closest(".config-location-group") || list;
    const location = locationGroup.dataset.sortLocation || list.dataset.sortLocation;
    const ids = [...locationGroup.querySelectorAll(".config-device[data-sort-id]")].map((item) =>
      Number(item.dataset.sortId)
    );
    await api("/api/hosts/reorder", {
      method: "PUT",
      body: JSON.stringify({
        location,
        ids,
      }),
    });
    return;
  }
  if (kind === "locations") {
    const ids = items.map((item) => Number(item.dataset.sortId));
    if (ids.some((id) => !id)) {
      throw new Error("Could not save the location order");
    }
    const parentRaw = list.dataset.sortParent || "";
    await api("/api/catalogs/locations/reorder", {
      method: "PUT",
      body: JSON.stringify({
        ids,
        parent_id: parentRaw ? Number(parentRaw) : null,
        siblings_only: true,
      }),
    });
    return;
  }
  if (kind === "location-groups") {
    const locations = state.catalogs.locations || [];
    const parentRaw = list.dataset.sortParent || "";
    const parentId = parentRaw ? Number(parentRaw) : null;
    const ids = items.map((item) => {
      const match = locations.find(
      (entry) => locationKey(entry) === item.dataset.sortId || String(entry.id) === item.dataset.sortId
    );
      return match ? match.id : null;
    });
    if (ids.some((id) => id == null)) {
      throw new Error("Could not save the location order");
    }
    for (const location of locationChildren(parentId)) {
      if (!ids.includes(location.id)) ids.push(location.id);
    }
    await api("/api/catalogs/locations/reorder", {
      method: "PUT",
      body: JSON.stringify({
        ids,
        parent_id: parentId,
        siblings_only: true,
      }),
    });
    return;
  }
  const ids =
    kind === "device-type-groups"
      ? catalogIdsForGroupOrder(items)
      : items.map((item) => Number(item.dataset.sortId));
  if (ids.some((id) => !id)) {
    throw new Error("Could not save the new order");
  }
  const expected =
    kind === "device-types"
      ? visibleDeviceTypes()
          .filter((item) => (item.group_name || "Ungrouped") === (list.dataset.sortGroup || ""))
          .map((item) => item.id)
      : kind === "device-type-groups"
        ? (state.catalogs.device_type_groups || []).map((item) => item.id)
        : ids;
  for (const id of expected) {
    if (!ids.includes(id)) ids.push(id);
  }
  const orderedIds = kind === "device-type-groups" ? pinnedDiscoveredGroupIds(ids) : ids;
  await api(`/api/catalogs/${kind}/reorder`, {
    method: "PUT",
    body: JSON.stringify({
      ids: orderedIds,
      group: list.dataset.sortGroup || "",
    }),
  });
  if (kind === "device-type-groups") {
    const groups = state.catalogs.device_type_groups || [];
    state.catalogs.device_type_groups = orderedIds
      .map((id) => groups.find((item) => item.id === id))
      .filter(Boolean);
    renderCatalogs();
  }
}

async function finishDrag() {
  if (!dragSession || dragSession.saving) return;
  const session = dragSession;
  session.saving = true;
  session.item.classList.remove("dragging");
  try {
    await persistSort(session.list);
    dragSession = null;
    await refresh();
    showToast("Order saved");
  } catch (error) {
    dragSession = null;
    showToast(error.message);
    await refresh();
  }
}

document.getElementById("view-config").addEventListener("dragstart", (event) => {
  const item = event.target.closest("[data-sort-item]");
  if (!item || event.target.closest("button, select, input, a")) {
    event.preventDefault();
    return;
  }
  const list = sortListFor(item);
  if (!list) {
    event.preventDefault();
    return;
  }
  dragSession = { item, list, saving: false };
  item.classList.add("dragging");
  event.dataTransfer.effectAllowed = "move";
  event.dataTransfer.setData("text/plain", item.dataset.sortId || "");
});

document.getElementById("view-config").addEventListener("dragover", (event) => {
  if (!dragSession) return;
  if (event.target !== dragSession.list && !dragSession.list.contains(event.target)) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "move";
  const target = sortItemsIn(dragSession.list).find(
    (item) => item !== dragSession.item && (item === event.target || item.contains(event.target))
  );
  if (!target) {
    dragSession.list.appendChild(dragSession.item);
    pinDiscoveredGroupFirst(dragSession.list);
    return;
  }
  const bounds = target.getBoundingClientRect();
  const before = event.clientY < bounds.top + bounds.height / 2;
  dragSession.list.insertBefore(dragSession.item, before ? target : target.nextSibling);
  pinDiscoveredGroupFirst(dragSession.list);
});

document.getElementById("view-config").addEventListener("drop", async (event) => {
  if (!dragSession) return;
  event.preventDefault();
  await finishDrag();
});

document.getElementById("view-config").addEventListener("dragend", async () => {
  await finishDrag();
});

document.getElementById("view-config").addEventListener("click", (event) => {
  const treeButton = event.target.closest("[data-collapse-location-tree]");
  if (treeButton) {
    const locationId = Number(treeButton.dataset.collapseLocationTree);
    if (state.collapsedConfigLocationTree.has(locationId)) state.collapsedConfigLocationTree.delete(locationId);
    else state.collapsedConfigLocationTree.add(locationId);
    renderLocationTree();
    return;
  }
  const addButton = event.target.closest("[data-add-sublocation]");
  if (addButton) {
    const parentId = Number(addButton.dataset.addSublocation);
    state.addingSublocationParentId = state.addingSublocationParentId === parentId ? null : parentId;
    state.addingSublocationFocus = Boolean(state.addingSublocationParentId);
    state.collapsedConfigLocationTree.delete(parentId);
    renderLocationTree();
    return;
  }
  const locationButton = event.target.closest("[data-collapse-location]");
  if (locationButton) {
    const location = locationButton.dataset.collapseLocation;
    if (state.collapsedConfigLocations.has(location)) state.collapsedConfigLocations.delete(location);
    else state.collapsedConfigLocations.add(location);
    renderConfig();
    return;
  }
  const typeButton = event.target.closest("[data-collapse-config-type]");
  if (typeButton) {
    const typeKey = typeButton.dataset.collapseConfigType;
    if (state.collapsedConfigDeviceTypes.has(typeKey)) state.collapsedConfigDeviceTypes.delete(typeKey);
    else state.collapsedConfigDeviceTypes.add(typeKey);
    renderConfig();
    return;
  }
  const button = event.target.closest("[data-collapse-group]");
  if (!button) return;
  const group = button.dataset.collapseGroup;
  if (group === "Discovered") return;
  if (state.collapsedConfigGroups.has(group)) state.collapsedConfigGroups.delete(group);
  else state.collapsedConfigGroups.add(group);
  renderCatalogs();
});

document.getElementById("field-device-type").addEventListener("change", (event) => {
  syncDiscoveredTypeSelect(event.target);
});

document.getElementById("view-config").addEventListener("submit", async (event) => {
  const form = event.target.closest("[data-sublocation-form]");
  if (!form) return;
  event.preventDefault();
  const parentId = Number(form.dataset.sublocationForm);
  const input = form.querySelector("input[name='name']");
  try {
    await api("/api/catalogs/locations", {
      method: "POST",
      body: JSON.stringify({
        name: input.value.trim(),
        parent_id: parentId,
      }),
    });
    state.addingSublocationParentId = null;
    state.collapsedConfigLocationTree.delete(parentId);
    await refresh();
    showToast("Sublocation saved");
  } catch (error) {
    showToast(error.message);
  }
});
document.getElementById("view-config").addEventListener("change", async (event) => {
  const parentSelect = event.target.closest("select[data-location-parent]");
  if (parentSelect) {
    try {
      await api(`/api/catalogs/locations/${parentSelect.dataset.locationParent}`, {
        method: "PUT",
        body: JSON.stringify({
          parent_id: parentSelect.value ? Number(parentSelect.value) : null,
        }),
      });
      await refresh();
      showToast("Location moved");
    } catch (error) {
      showToast(error.message);
      await refresh();
    }
    return;
  }
  const select = event.target.closest("select[data-device-type-group]");
  if (!select) return;
  if (!select.value) return;
  try {
    await api(`/api/catalogs/device-types/${select.dataset.deviceTypeGroup}`, {
      method: "PUT",
      body: JSON.stringify({ group: select.value }),
    });
    await refresh();
    showToast("Device type group updated");
  } catch (error) {
    showToast(error.message);
    await refresh();
  }
});
function catalogItemsFor(key) {
  return {
    locations: state.catalogs.locations,
    "device-types": state.catalogs.device_types,
    "device-type-groups": state.catalogs.device_type_groups,
  }[key] || [];
}

function catalogUsage(key, item) {
  if (key === "locations") {
    return state.hosts.filter((host) => host.location_id === item.id || host.location === locationKey(item)).length;
  }
  if (key === "device-types") {
    return state.hosts.filter((host) => host.device_type === item.name).length;
  }
  if (key === "device-type-groups") {
    return (state.catalogs.device_types || []).filter((entry) => entry.group_name === item.name).length;
  }
  return 0;
}

function fillReassignSelect(key, currentName, replacements) {
  const select = document.getElementById("reassign-select");
  if (key === "device-types") {
    const groups = new Map();
    for (const item of visibleDeviceTypes()) {
      if (item.name === currentName) continue;
      const group = item.group_name || "Ungrouped";
      if (!groups.has(group)) groups.set(group, []);
      groups.get(group).push(item.name);
    }
    const parts = [`<option value="">Select a replacement…</option>`];
    for (const [group, names] of groups.entries()) {
      parts.push(`<optgroup label="${escapeHtml(group)}">`);
      for (const name of names) {
        parts.push(`<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`);
      }
      parts.push("</optgroup>");
    }
    select.innerHTML = parts.join("");
  } else {
    select.innerHTML = [`<option value="">Select a replacement…</option>`]
      .concat(
        replacements.map((name) => `<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`)
      )
      .join("");
  }
  select.disabled = replacements.length === 0;
}

function openReassignDialog({ key, id, name, assignedTo, replacements, usageCount }) {
  reassignDialog.dataset.catalog = key;
  reassignDialog.dataset.id = String(id);
  document.getElementById("reassign-title").textContent = `Reassign ${name}`;
  const targetLabel = assignedTo === "device types" ? "device types" : "devices";
  const countLabel = usageCount === 1 ? `1 ${targetLabel.slice(0, -1)}` : `${usageCount} ${targetLabel}`;
  const message = document.getElementById("reassign-message");
  const errorEl = document.getElementById("reassign-error");
  const confirmBtn = document.getElementById("confirm-reassign-btn");
  errorEl.hidden = true;
  if (!replacements.length) {
    message.textContent = `${name} is still assigned to ${countLabel}. Add another option first, then delete this one.`;
    confirmBtn.disabled = true;
  } else {
    message.textContent = `${name} is still assigned to ${countLabel}. Choose a replacement before deleting it.`;
    confirmBtn.disabled = false;
  }
  fillReassignSelect(key, name, replacements);
  reassignDialog.showModal();
}

function closeReassignDialog() {
  reassignDialog.close();
  reassignForm.reset();
  document.getElementById("reassign-error").hidden = true;
}

async function deleteCatalogOption(key, id, reassignTo = "") {
  const query = reassignTo ? `?reassign_to=${encodeURIComponent(reassignTo)}` : "";
  await api(`/api/catalogs/${key}/${id}${query}`, { method: "DELETE" });
  await refresh();
  showToast(reassignTo ? "Reassigned and deleted" : "Option deleted");
}

document.getElementById("view-config").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-catalog-delete]");
  if (!button) return;
  const key = button.dataset.catalogDelete;
  const item = catalogItemsFor(key).find((entry) => String(entry.id) === button.dataset.id);
  if (!item) return;
  const usageCount = catalogUsage(key, item);
  if (usageCount) {
    const replacements = catalogItemsFor(key)
      .map((entry) => (key === "locations" ? locationKey(entry) : entry.name))
      .filter((name) => name !== (key === "locations" ? locationKey(item) : item.name));
    openReassignDialog({
      key,
      id: item.id,
      name: key === "locations" ? locationKey(item) : item.name,
      assignedTo: key === "device-type-groups" ? "device types" : "devices",
      replacements,
      usageCount,
    });
    return;
  }
  const childCount = key === "locations" ? locationChildren(item.id).length : 0;
  const confirmText = childCount
    ? "Delete this location? Its sublocations will move up one level."
    : "Delete this option?";
  if (!window.confirm(confirmText)) return;
  try {
    await deleteCatalogOption(key, item.id);
  } catch (error) {
    if (error.status === 409 && error.detail && error.detail.code === "in_use") {
      openReassignDialog({
        key,
        id: item.id,
        name: error.detail.name || item.name,
        assignedTo: error.detail.assigned_to || "devices",
        replacements: error.detail.replacements || [],
        usageCount: 1,
      });
      return;
    }
    showToast(error.message);
  }
});
document.getElementById("close-reassign-btn").addEventListener("click", closeReassignDialog);
document.getElementById("cancel-reassign-btn").addEventListener("click", closeReassignDialog);
reassignForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const errorEl = document.getElementById("reassign-error");
  const replacement = document.getElementById("reassign-select").value.trim();
  if (!replacement) {
    errorEl.hidden = false;
    errorEl.textContent = "Select a replacement first";
    return;
  }
  try {
    await deleteCatalogOption(reassignDialog.dataset.catalog, reassignDialog.dataset.id, replacement);
    closeReassignDialog();
  } catch (error) {
    errorEl.hidden = false;
    errorEl.textContent = error.message;
  }
});

document.getElementById("close-dialog-btn").addEventListener("click", () => dialog.close());
document.getElementById("cancel-dialog-btn").addEventListener("click", () => dialog.close());
document.getElementById("add-method-btn").addEventListener("click", () => {
  methodsList.appendChild(methodRow());
});
document.getElementById("config-add-method-btn").addEventListener("click", () => {
  configMethodsList.appendChild(methodRow());
});
bindMethodList(methodsList, "field-ip");
bindMethodList(configMethodsList, "config-ip");

document.getElementById("search-input").addEventListener("input", (event) => {
  state.query = event.target.value;
  render();
});
document.getElementById("group-by").addEventListener("change", (event) => {
  state.groupBy = event.target.value;
  render();
});
document.getElementById("status-filter").addEventListener("change", (event) => {
  state.statusFilter = event.target.value;
  render();
});
document.getElementById("devices-summary-btn").addEventListener("click", () => {
  state.devicesView = "summary";
  state.expandedDeviceTypes.clear();
  renderDevices();
});
document.getElementById("devices-detail-btn").addEventListener("click", () => {
  state.devicesView = "detail";
  renderDevices();
});

dashboardList.addEventListener("click", (event) => {
  const locationButton = event.target.closest("button[data-collapse-dashboard-location]");
  if (locationButton) {
    const location = locationButton.dataset.collapseDashboardLocation;
    if (state.dashboardMode === "collapsed") {
      state.dashboardMode = "detail";
      state.collapsedDashboardLocations.delete(location);
    } else if (state.collapsedDashboardLocations.has(location)) {
      state.collapsedDashboardLocations.delete(location);
    } else {
      state.collapsedDashboardLocations.add(location);
    }
    renderDashboard();
    return;
  }
  const hostNode = event.target.closest("[data-dashboard-host]");
  if (hostNode && !event.target.closest("button[data-dashboard-toggle]")) {
    openDashboardDevice(Number(hostNode.dataset.dashboardHost));
    return;
  }
  const locationCard = event.target.closest("[data-dashboard-location]");
  if (locationCard && !event.target.closest("button[data-dashboard-toggle]")) {
    state.dashboardLocation = locationCard.dataset.dashboardLocation;
    if (state.dashboardMode === "collapsed") {
      state.dashboardMode = "detail";
      if (state.dashboardLayout === "list") {
        state.collapsedDashboardLocations = new Set(
          dashboardLocationGroups(state.hosts)
            .map(([location]) => location)
            .filter((location) => location !== state.dashboardLocation)
        );
      }
    }
    if (state.dashboardLayout === "list") {
      state.collapsedDashboardLocations.delete(state.dashboardLocation);
    }
    renderDashboard();
    return;
  }
  const button = event.target.closest("button[data-dashboard-toggle]");
  if (!button) return;
  const hostId = Number(button.dataset.dashboardToggle);
  if (state.dashboardMode === "expanded") {
    state.dashboardMode = "detail";
  }
  if (state.expandedHosts.has(hostId)) {
    state.expandedHosts.delete(hostId);
  } else {
    state.expandedHosts.add(hostId);
  }
  renderDashboard();
});
document.querySelectorAll("[data-dashboard-layout]").forEach((button) => {
  button.addEventListener("click", () => {
    state.dashboardLayout = button.dataset.dashboardLayout;
    renderDashboard();
  });
});
document.querySelectorAll("[data-dashboard-mode]").forEach((button) => {
  button.addEventListener("click", () => {
    state.dashboardMode = button.dataset.dashboardMode;
    if (state.dashboardMode === "expanded") {
      state.expandedHosts = new Set(state.hosts.filter(dashboardExpandable).map((host) => host.id));
    }
    if (state.dashboardMode !== "expanded") {
      state.expandedHosts = new Set();
    }
    renderDashboard();
  });
});
document.getElementById("dashboard-split-screen-btn").addEventListener("click", () => {
  state.dashboardSplitScreen = !state.dashboardSplitScreen;
  setView("dashboard");
});
document.getElementById("dashboard-expand-btn").addEventListener("click", () => {
  if (state.dashboardMode === "expanded") {
    state.dashboardMode = "detail";
    state.expandedHosts = new Set();
  } else {
    state.dashboardMode = "expanded";
    state.expandedHosts = new Set(state.hosts.filter(dashboardExpandable).map((host) => host.id));
  }
  renderDashboard();
});
document.getElementById("check-all-btn").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    await api("/api/hosts/check", { method: "POST" });
    await refresh();
    showToast("Status checks complete");
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const errorEl = document.getElementById("form-error");
  const hostId = document.getElementById("host-id").value;
  try {
    const payload = readForm();
    if (state.discoverConfigureIndex != null) {
      const listed = state.lastDiscover?.listed || [];
      const current = listed[state.discoverConfigureIndex];
      if (!current) {
        throw new Error("That fetch result is no longer available");
      }
      listed[state.discoverConfigureIndex] = {
        ...current,
        ...payload,
        selected: true,
      };
      dialog.close();
      renderDiscoverResults();
      showToast("Configuration saved. Add the device when you are ready.");
      return;
    }
    if (hostId) {
      await api(`/api/hosts/${hostId}`, { method: "PUT", body: JSON.stringify(payload) });
    } else {
      await api("/api/hosts", { method: "POST", body: JSON.stringify(payload) });
    }
    dialog.close();
    await refresh();
    showToast("Host saved");
  } catch (error) {
    errorEl.hidden = false;
    errorEl.textContent = error.message;
  }
});

configForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const errorEl = document.getElementById("config-error");
  try {
    await api("/api/hosts", { method: "POST", body: JSON.stringify(readConfigForm()) });
    resetConfigForm();
    setAddDeviceFormVisible(false);
    await refresh();
    showToast("Device saved");
  } catch (error) {
    errorEl.hidden = false;
    errorEl.textContent = error.message;
  }
});

function closeDiscoverDialog() {
  document.getElementById("discover-error").hidden = true;
}

function closeApiKeysDialog() {
  apiKeysDialog.close();
  document.getElementById("api-keys-error").hidden = true;
}

async function openApiKeysDialog() {
  const list = document.getElementById("api-keys-list");
  const errorEl = document.getElementById("api-keys-error");
  errorEl.hidden = true;
  list.innerHTML = `<p class="muted">Loading saved API keys…</p>`;
  apiKeysDialog.showModal();
  try {
    const payload = await api("/api/discovery/keys");
    const keys = payload.keys || [];
    if (!keys.length) {
      list.innerHTML = `<p class="empty">No API keys are saved yet.</p>`;
      return;
    }
    list.innerHTML = keys
      .map(
        (item) => `
          <article class="api-key-row">
            <header>
              <div>
                <strong>${escapeHtml(item.name)}</strong>
                <div class="muted">${escapeHtml(item.label)}${item.url ? ` · ${escapeHtml(item.url)}` : ""}</div>
              </div>
              <button type="button" class="btn ghost" data-copy-api-key="${escapeHtml(item.value)}">Copy</button>
            </header>
            <div class="api-key-value">${escapeHtml(item.value)}</div>
          </article>
        `
      )
      .join("");
  } catch (error) {
    list.innerHTML = "";
    errorEl.hidden = false;
    errorEl.textContent = error.message;
  }
}

document.getElementById("vendor-docs-btn").addEventListener("click", () => {
  const url = document.getElementById("vendor-docs-btn").dataset.docsUrl;
  if (url) {
    window.open(url, "_blank", "noopener,noreferrer");
  }
});

document.getElementById("add-integration-btn").addEventListener("click", () => {
  const show = integrationForm.hidden;
  if (show) {
    fillIntegrationForm();
    setIntegrationFormVisible(true);
    return;
  }
  setIntegrationFormVisible(false);
});

document.getElementById("cancel-integration-btn").addEventListener("click", () => {
  setIntegrationFormVisible(false);
});

document.getElementById("integration-category").addEventListener("change", () => {
  fillIntegrationProviders(document.getElementById("integration-category").value);
  renderVendorFields(null);
  document.getElementById("controller-status").textContent = "Pick a provider to enter API connection details.";
});

document.getElementById("integration-provider").addEventListener("change", () => {
  const vendor = selectedIntegration();
  const saved = vendor ? savedIntegration(vendor.id) : null;
  renderVendorFields(vendor, saved?.fields || {});
  document.getElementById("integration-form-title").textContent = vendor ? `Edit ${vendor.name}` : "Add integration";
  document.getElementById("controller-status").textContent = vendor
    ? saved?.configured
      ? `${vendor.name} settings are saved. Test the connection to confirm access.`
      : `Enter the ${vendor.name} API details, then save and test the connection.`
    : "Pick a provider to enter API connection details.";
});

document.getElementById("integration-list").addEventListener("click", async (event) => {
  const edit = event.target.closest("button[data-integration-edit]");
  const test = event.target.closest("button[data-integration-test]");
  if (edit) {
    fillIntegrationForm(edit.dataset.integrationEdit);
    setIntegrationFormVisible(true);
    return;
  }
  if (!test) {
    return;
  }
  try {
    const result = await api(`/api/integrations/${test.dataset.integrationTest}/test`, { method: "POST" });
    const vendor = integrationCatalog().find((item) => item.id === test.dataset.integrationTest);
    showToast(
      vendor?.category === "monitoring"
        ? `${vendor.name} connection works`
        : `Connected to ${result.url}. Read ${result.devices} device${result.devices === 1 ? "" : "s"}.`
    );
  } catch (error) {
    showToast(error.message);
  }
});

integrationForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const errorEl = document.getElementById("controller-error");
  errorEl.hidden = true;
  const vendor = document.getElementById("integration-provider").value;
  if (!vendor) {
    errorEl.hidden = false;
    errorEl.textContent = "Select a provider first";
    return;
  }
  try {
    state.integrations = await api(`/api/integrations/${vendor}`, {
      method: "PUT",
      body: JSON.stringify({ vendor, fields: readVendorFields() }),
    });
    setIntegrationFormVisible(false);
    renderIntegrationList();
    fillDiscoverSources();
    showToast("Integration saved");
  } catch (error) {
    errorEl.hidden = false;
    errorEl.textContent = error.message;
  }
});

document.getElementById("controller-test-btn").addEventListener("click", async () => {
  const errorEl = document.getElementById("controller-error");
  const status = document.getElementById("controller-status");
  errorEl.hidden = true;
  const vendor = document.getElementById("integration-provider").value;
  if (!vendor) {
    errorEl.hidden = false;
    errorEl.textContent = "Select a provider first";
    return;
  }
  try {
    state.integrations = await api(`/api/integrations/${vendor}`, {
      method: "PUT",
      body: JSON.stringify({ vendor, fields: readVendorFields() }),
    });
    const result = await api(`/api/integrations/${vendor}/test`, { method: "POST" });
    const selected = selectedIntegration();
    status.textContent =
      selected?.category === "monitoring"
        ? `Connected to ${result.url}.`
        : `Connected to ${result.url}. Read ${result.devices} device${result.devices === 1 ? "" : "s"} and ${result.clients} client${result.clients === 1 ? "" : "s"}.`;
    showToast("Integration connection works");
  } catch (error) {
    errorEl.hidden = false;
    errorEl.textContent = error.message;
  }
});

document.getElementById("add-device-btn").addEventListener("click", () => {
  const show = configForm.hidden;
  if (show) {
    resetConfigForm();
    setAddDeviceFormVisible(true);
    document.getElementById("config-name").focus();
    return;
  }
  setAddDeviceFormVisible(false);
});

document.getElementById("cancel-add-device-btn").addEventListener("click", () => {
  resetConfigForm();
  setAddDeviceFormVisible(false);
});

document.getElementById("show-api-keys-btn").addEventListener("click", () => {
  openApiKeysDialog();
});
document.getElementById("close-api-keys-btn").addEventListener("click", closeApiKeysDialog);
document.getElementById("close-api-keys-footer-btn").addEventListener("click", closeApiKeysDialog);
document.getElementById("api-keys-list").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-copy-api-key]");
  if (!button) {
    return;
  }
  try {
    await navigator.clipboard.writeText(button.dataset.copyApiKey);
    showToast("Copied API key");
  } catch {
    showToast("Copy failed");
  }
});

function discoverTypeCheckboxes() {
  return [...discoverForm.querySelectorAll('input[name="device_types"]')];
}

function syncDiscoverSelectAllButton() {
  const button = document.getElementById("discover-select-all-btn");
  if (!button) return;
  const boxes = discoverTypeCheckboxes();
  const allSelected = boxes.length > 0 && boxes.every((input) => input.checked);
  button.textContent = allSelected ? "Clear all" : "Select all";
}

document.getElementById("discover-source").addEventListener("change", () => {
  syncDiscoverRanges();
});
document.getElementById("discover-select-all-btn").addEventListener("click", () => {
  const boxes = discoverTypeCheckboxes();
  const selectAll = boxes.some((input) => !input.checked);
  boxes.forEach((input) => {
    input.checked = selectAll;
  });
  syncDiscoverSelectAllButton();
});
discoverForm.addEventListener("change", (event) => {
  if (event.target.matches('input[name="device_types"]')) {
    syncDiscoverSelectAllButton();
  }
});
document.getElementById("add-discover-range-btn").addEventListener("click", () => {
  const values = [...document.querySelectorAll("#discover-range-list input[name='networks']")].map((input) => input.value);
  values.push("");
  renderDiscoverRanges(values);
  const inputs = document.querySelectorAll("#discover-range-list input[name='networks']");
  inputs[inputs.length - 1]?.focus();
});
document.getElementById("discover-range-list").addEventListener("click", (event) => {
  const button = event.target.closest("[data-remove-discover-range]");
  if (!button) return;
  const row = button.closest(".discover-range-row");
  const values = [...document.querySelectorAll("#discover-range-list .discover-range-row")]
    .filter((item) => item !== row)
    .map((item) => item.querySelector("input[name='networks']")?.value || "");
  renderDiscoverRanges(values.length ? values : [""]);
});

discoverForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const errorEl = document.getElementById("discover-error");
  const button = document.getElementById("confirm-discover-btn");
  const location = document.getElementById("discover-location").value.trim();
  const source = document.getElementById("discover-source").value;
  const deviceTypes = [...discoverForm.querySelectorAll('input[name="device_types"]:checked')].map(
    (input) => input.value
  );
  if (!location) {
    errorEl.hidden = false;
    errorEl.textContent = "Select a location first";
    return;
  }
  if (!source) {
    errorEl.hidden = false;
    errorEl.textContent = "Select a source first";
    return;
  }
  if (!deviceTypes.length) {
    errorEl.hidden = false;
    errorEl.textContent = "Select at least one device type to import";
    return;
  }
  const networks = source === "local" ? discoverRangeValues() : [];
  if (source === "local") {
    if (!networks.length) {
      errorEl.hidden = false;
      errorEl.textContent = "Enter at least one IP range in CIDR form, for example 192.168.1.0/24";
      return;
    }
    const invalid = networks.find((value) => !isCidrRange(value));
    if (invalid) {
      errorEl.hidden = false;
      errorEl.textContent = `${invalid} must include a CIDR prefix, for example 192.168.1.0/24`;
      return;
    }
  }
  button.disabled = true;
  button.textContent = "Fetching…";
  errorEl.hidden = true;
  startDiscoverProgress(source);
  try {
    const result = await api("/api/hosts/discover", {
      method: "POST",
      body: JSON.stringify({
        location,
        device_types: deviceTypes,
        use_controller: source !== "local",
        integration: source === "local" ? "" : source,
        networks,
      }),
    });
    state.lastDiscover = {
      ...result,
      listed: (result.listed || []).map((host) => ({ ...host, selected: false })),
    };
    await refresh();
    renderDiscoverResults();
    showToast(
      result.listed.length
        ? `Found ${result.listed.length} new device${result.listed.length === 1 ? "" : "s"}`
        : "No new devices found"
    );
  } catch (error) {
    errorEl.hidden = false;
    errorEl.textContent = error.message;
  } finally {
    stopDiscoverProgress();
    button.disabled = false;
    button.textContent = "Fetch";
  }
});

document.getElementById("discover-results-list").addEventListener("click", (event) => {
  const checkbox = event.target.closest("input[data-discover-select]");
  if (checkbox) {
    const index = Number(checkbox.dataset.discoverSelect);
    const host = state.lastDiscover?.listed?.[index];
    if (host) {
      host.selected = checkbox.checked;
      renderDiscoverResults();
    }
    return;
  }
  const row = event.target.closest("[data-discover-result]");
  if (!row) return;
  const index = Number(row.dataset.discoverResult);
  const host = state.lastDiscover?.listed?.[index];
  if (!isDiscoverResultVisible(host)) return;
  openDialog(host, { discoverIndex: index });
});
document.getElementById("discover-results-list").addEventListener("change", (event) => {
  const checkbox = event.target.closest("input[data-discover-select]");
  if (!checkbox) return;
  const index = Number(checkbox.dataset.discoverSelect);
  const host = state.lastDiscover?.listed?.[index];
  if (!host) return;
  host.selected = checkbox.checked;
  renderDiscoverResults();
});
document.getElementById("discover-clear-results-btn").addEventListener("click", () => {
  state.lastDiscover = null;
  renderDiscoverResults();
});
document.getElementById("discover-add-selected-btn").addEventListener("click", async () => {
  const button = document.getElementById("discover-add-selected-btn");
  const listed = state.lastDiscover?.listed || [];
  const selected = listed.filter((host) => host.selected && isDiscoverResultVisible(host));
  if (!selected.length) {
    showToast("Select at least one device to add");
    return;
  }
  button.disabled = true;
  try {
    const result = await api("/api/hosts/discover/import", {
      method: "POST",
      body: JSON.stringify({
        devices: selected.map((host) => ({
          name: host.name,
          location: host.location,
          device_type: host.device_type,
          model: host.model || "",
          ip_or_hostname: host.ip_or_hostname,
          tags: host.tags || [],
          connection_methods: host.connection_methods || [],
          source_node: host.source_node || "",
          source_id: host.source_id || "",
          category: host.category || "",
        })),
      }),
    });
    const addedAddresses = new Set((result.added || []).map((host) => host.ip_or_hostname));
    const skipped = new Set(result.skipped || []);
    state.lastDiscover.listed = listed.filter(
      (host) => !addedAddresses.has(host.ip_or_hostname) && !skipped.has(host.ip_or_hostname)
    );
    state.lastDiscover.skipped = [...new Set([...(state.lastDiscover.skipped || []), ...addedAddresses, ...skipped])];
    await refresh();
    renderDiscoverResults();
    showToast(`Added ${result.added.length} device${result.added.length === 1 ? "" : "s"}`);
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
    renderDiscoverResults();
  }
});

document.getElementById("delete-host-btn").addEventListener("click", async () => {
  const hostId = document.getElementById("host-id").value;
  if (!hostId || !window.confirm("Delete this host?")) return;
  try {
    await api(`/api/hosts/${hostId}`, { method: "DELETE" });
    dialog.close();
    await refresh();
    showToast("Host deleted");
  } catch (error) {
    showToast(error.message);
  }
});

document.getElementById("setup-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const password = document.getElementById("setup-password").value;
  if (!passwordsMatch(password, document.getElementById("setup-password-confirm").value, "setup-error")) return;
  setAuthError("setup-error", "");
  try {
    const result = await api("/api/auth/setup", {
      method: "POST",
      body: JSON.stringify({
        username: document.getElementById("setup-username").value.trim(),
        password,
      }),
    });
    state.username = result.username;
    showRecoveryCode(result.recovery_code);
  } catch (error) {
    setAuthError("setup-error", error.message);
  }
});

document.getElementById("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  setAuthError("login-error", "");
  try {
    const result = await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        username: document.getElementById("login-username").value.trim(),
        password: document.getElementById("login-password").value,
      }),
    });
    document.getElementById("login-form").reset();
    await enterApp(result.username);
  } catch (error) {
    setAuthError("login-error", error.message);
  }
});

document.getElementById("forgot-password-btn").addEventListener("click", () => {
  document.getElementById("forgot-username").value = document.getElementById("login-username").value;
  setAuthError("forgot-error", "");
  showAuthCard("forgot-form");
});

document.getElementById("forgot-back-btn").addEventListener("click", () => {
  setAuthError("login-error", "");
  showAuthCard("login-form");
});

document.getElementById("forgot-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const password = document.getElementById("forgot-password").value;
  if (!passwordsMatch(password, document.getElementById("forgot-password-confirm").value, "forgot-error")) return;
  setAuthError("forgot-error", "");
  try {
    const result = await api("/api/auth/forgot", {
      method: "POST",
      body: JSON.stringify({
        username: document.getElementById("forgot-username").value.trim(),
        recovery_code: document.getElementById("forgot-recovery").value.trim(),
        new_password: password,
      }),
    });
    state.username = result.username;
    document.getElementById("forgot-form").reset();
    showRecoveryCode(result.recovery_code);
  } catch (error) {
    setAuthError("forgot-error", error.message);
  }
});

document.getElementById("recovery-continue-btn").addEventListener("click", async () => {
  await enterApp(state.username);
});

document.getElementById("logout-btn").addEventListener("click", async () => {
  try {
    await api("/api/auth/logout", { method: "POST" });
  } catch (_error) {
    // Still return to the login screen if the session is already gone.
  }
  showLoggedOut(false);
});

const addUserDialog = document.getElementById("add-user-dialog");

function closeAddUserDialog() {
  addUserDialog.close();
  document.getElementById("create-user-form").reset();
  setAuthError("create-user-error", "");
}

document.getElementById("add-user-btn").addEventListener("click", () => {
  document.getElementById("create-user-form").reset();
  setAuthError("create-user-error", "");
  addUserDialog.showModal();
});
document.getElementById("close-add-user-btn").addEventListener("click", closeAddUserDialog);
document.getElementById("cancel-add-user-btn").addEventListener("click", closeAddUserDialog);

document.getElementById("user-list").addEventListener("click", (event) => {
  const row = event.target.closest("[data-user-id]");
  if (!row) return;
  state.selectedUserId = Number(row.dataset.userId);
  loadUsers().catch((error) => showToast(error.message));
});

document.getElementById("create-user-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const password = document.getElementById("create-user-password").value;
  if (!passwordsMatch(password, document.getElementById("create-user-password-confirm").value, "create-user-error")) return;
  setAuthError("create-user-error", "");
  try {
    const result = await api("/api/users", {
      method: "POST",
      body: JSON.stringify({
        username: document.getElementById("create-user-username").value.trim(),
        password,
        role: document.getElementById("create-user-role").value,
      }),
    });
    closeAddUserDialog();
    await loadUsers();
    const recoveryEl = document.getElementById("create-user-recovery");
    recoveryEl.hidden = false;
    recoveryEl.textContent = `Save this recovery code for ${result.username}: ${result.recovery_code}`;
    showToast("User created");
  } catch (error) {
    setAuthError("create-user-error", error.message);
  }
});

document.getElementById("delete-user-btn").addEventListener("click", async () => {
  const user = selectedUser();
  if (!user) {
    setAuthError("change-password-error", "Select a user first");
    return;
  }
  if (!window.confirm(`Delete ${user.username}?`)) return;
  setAuthError("change-password-error", "");
  try {
    await api(`/api/users/${user.id}`, { method: "DELETE" });
    state.selectedUserId = null;
    document.getElementById("change-password-form").reset();
    await loadUsers();
    showToast(`Deleted ${user.username}`);
  } catch (error) {
    setAuthError("change-password-error", error.message);
  }
});

document.getElementById("change-password-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const user = selectedUser();
  if (!user) {
    setAuthError("change-password-error", "Select a user first");
    return;
  }
  const password = document.getElementById("change-password-new").value;
  if (!passwordsMatch(password, document.getElementById("change-password-confirm").value, "change-password-error")) return;
  setAuthError("change-password-error", "");
  try {
    await api(`/api/users/${user.id}/password`, {
      method: "PUT",
      body: JSON.stringify({ new_password: password }),
    });
    document.getElementById("change-password-form").reset();
    syncPasswordForm();
    showToast(`Password changed for ${user.username}`);
  } catch (error) {
    setAuthError("change-password-error", error.message);
  }
});

document.getElementById("save-view-btn").addEventListener("click", () => {
  openSaveViewDialog();
});
document.getElementById("close-save-view-btn").addEventListener("click", closeSaveViewDialog);
document.getElementById("cancel-save-view-btn").addEventListener("click", closeSaveViewDialog);
document.getElementById("save-view-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  await saveNamedView();
});
document.getElementById("save-view-list").addEventListener("click", async (event) => {
  const applyBtn = event.target.closest("[data-save-view-apply]");
  const defaultBtn = event.target.closest("[data-save-view-default]");
  const deleteBtn = event.target.closest("[data-save-view-delete]");
  if (applyBtn) {
    await applyNamedView(applyBtn.dataset.saveViewApply);
    return;
  }
  if (defaultBtn) {
    await setDefaultNamedView(defaultBtn.dataset.saveViewDefault);
    return;
  }
  if (deleteBtn) {
    await deleteNamedView(deleteBtn.dataset.saveViewDelete);
  }
});

async function refreshUpdateStatus() {
  try {
    const version = await api("/api/version");
    state.version = version.version || "";
  } catch (error) {
    state.version = "";
  }
  try {
    state.update = await api("/api/update");
  } catch (error) {
    state.update = { update_available: false, current_version: state.version, latest_version: state.version, release_notes: {} };
  }
  renderUpdateChrome();
}

function renderUpdateChrome() {
  const appVersion = document.getElementById("app-version");
  if (appVersion) {
    appVersion.textContent = state.version ? `Version ${state.version}` : "";
    appVersion.hidden = state.view !== "dashboard" || !state.version;
  }
  const notice = document.getElementById("dashboard-update-notice");
  if (notice) {
    const latest = state.update.latest_version || "";
    notice.textContent = latest ? `An update is available: ${latest}` : "An update is available.";
    notice.hidden = state.view !== "dashboard" || !state.update.update_available;
  }
  const updateTab = document.getElementById("config-update-tab");
  if (updateTab) updateTab.hidden = !isAdmin() || !state.update.update_available;
  const updateBtn = document.getElementById("config-update-btn");
  const updateStatus = document.getElementById("config-update-status");
  if (updateStatus) {
    if (state.update.update_available) {
      updateStatus.textContent = `Version ${state.update.current_version} is installed. Version ${state.update.latest_version} is available.`;
    } else if (state.update.checked === false && state.update.detail) {
      updateStatus.textContent = state.update.detail;
    } else {
      updateStatus.textContent = `Version ${state.version || state.update.current_version || ""} is the latest release.`;
    }
  }
  if (updateBtn) updateBtn.hidden = !isAdmin() || !state.update.update_available;
  renderUpdateNotes();
  if (state.view === "config" && state.configView === "updates" && !state.update.update_available) {
    setConfigView("locations");
  }
}

function fillUpdateNoteList(elementId, items) {
  const list = document.getElementById(elementId);
  if (!list) return;
  const values = Array.isArray(items) ? items.filter(Boolean) : [];
  list.innerHTML = values.length
    ? values.map((item) => `<li>${escapeHtml(item)}</li>`).join("")
    : "<li>None.</li>";
}

function renderUpdateNotes() {
  const notesBox = document.getElementById("config-update-notes");
  if (!notesBox) return;
  const available = Boolean(state.update.update_available);
  notesBox.hidden = !available;
  if (!available) return;
  const notes = state.update.release_notes || {};
  fillUpdateNoteList("update-notes-new", notes.new_functionality);
  fillUpdateNoteList("update-notes-docs", notes.user_documentation);
  fillUpdateNoteList("update-notes-gui", notes.gui_changes);
  fillUpdateNoteList("update-notes-security", notes.security_updates);
  if (state.update.notes_detail) {
    const status = document.getElementById("config-update-status");
    if (status && !status.textContent.includes(state.update.notes_detail)) {
      status.textContent = `${status.textContent} ${state.update.notes_detail}`;
    }
  }
}

document.getElementById("config-update-btn")?.addEventListener("click", async () => {
  if (!isAdmin() || !state.update.update_available) return;
  if (!window.confirm(`Update Homelab Monitor to ${state.update.latest_version}?`)) return;
  try {
    await api("/api/update", { method: "POST" });
    showToast("Update installed. The service is restarting.");
  } catch (error) {
    showToast(error.message);
  }
});

resetConfigForm();
setAddDeviceFormVisible(false);
setIntegrationFormVisible(false);
setConfigView("locations");
setView("dashboard");
window.addEventListener("resize", () => {
  syncStickyOffset();
  drawTopologyLines();
  scheduleLocationRelationAlign();
});
window.addEventListener("pageshow", (event) => {
  if (!event.persisted || document.body.classList.contains("logged-out")) return;
  startBackgroundIconPoll();
});
boot();
