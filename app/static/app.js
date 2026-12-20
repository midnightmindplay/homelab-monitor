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
  configView: "locations",
  devicesView: "summary",
  expandedHosts: new Set(),
  expandedDeviceTypes: new Set(),
  collapsedConfigGroups: new Set(),
  collapsedConfigLocations: new Set(),
  collapsedConfigDeviceTypes: new Set(),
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
    .replaceAll('"', "&quot;");
}

function showToast(message) {
  toastEl.hidden = false;
  toastEl.textContent = message;
  window.clearTimeout(showToast.timer);
  showToast.timer = window.setTimeout(() => {
    toastEl.hidden = true;
  }, 2200);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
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
    throw error;
  }
  return data;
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

function syncDashboardExpandButton() {
  const button = document.getElementById("dashboard-expand-btn");
  if (!button) return;
  const expandable = state.hosts.filter(dashboardExpandable);
  const allExpanded =
    expandable.length > 0 && expandable.every((host) => state.expandedHosts.has(host.id));
  button.textContent = allExpanded ? "Collapse all" : "Expand all";
  button.disabled = expandable.length === 0;
}

function setView(view) {
  state.view = view;
  document.querySelectorAll(".menu-btn[data-view]").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === view);
  });
  document.getElementById("view-dashboard").hidden = view !== "dashboard";
  document.getElementById("view-devices").hidden = view !== "devices";
  document.getElementById("view-config").hidden = view !== "config";
  if (view === "config") {
    setConfigView(state.configView);
  }
  render();
}

function renderDashboard() {
  const summary = document.getElementById("dashboard-summary");
  if (!state.hosts.length) {
    summary.textContent = "No devices yet. Add some in Config.";
    dashboardList.innerHTML = `<div class="empty">No devices to show. Open Config to add the first one.</div>`;
    syncDashboardExpandButton();
    return;
  }
  const up = state.hosts.filter((host) => host.last_status === "up").length;
  const degraded = state.hosts.filter((host) => host.last_status === "degraded").length;
  const down = state.hosts.filter((host) => host.last_status === "down").length;
  summary.textContent = `${state.hosts.length} devices · ${up} up · ${degraded} warning · ${down} down`;
  dashboardList.innerHTML = state.hosts
    .map((host) => {
      const percent = uptimePercent(host.recent_checks || []);
      const percentLabel = percent == null ? "n/a" : `${percent}%`;
      const methods = host.method_checks || [];
      const expanded = state.expandedHosts.has(host.id);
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
      const summaryMeta = expanded
        ? ""
        : `<span class="muted">${escapeHtml(percentLabel)} recent uptime</span>`;
      const summaryBar = expanded
        ? ""
        : `<div class="uptime-bar" aria-label="${escapeHtml(host.name)} summary uptime history">${uptimeBar(host.recent_checks, `${host.name} summary`)}</div>`;
      const summaryChecked = expanded
        ? ""
        : `<div class="uptime-checked">${escapeHtml(formatLastChecked(host.last_checked_at))}</div>`;
      return `
        <article class="uptime-card ${escapeHtml(host.last_status || "unknown")}${expanded ? " expanded" : ""}">
          <div class="uptime-row${expanded ? " expanded" : ""}">
            <div class="uptime-name">
              <div class="uptime-name-row">
                ${toggle}
                <strong>${escapeHtml(host.name)}</strong>
              </div>
              ${summaryMeta}
            </div>
            ${summaryBar}
            ${summaryChecked}
          </div>
          ${methodRows}
        </article>
      `;
    })
    .join("");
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
    <article class="card">
      <div class="card-head">
        <div>
          <h3>${escapeHtml(host.name)}</h3>
          <p class="meta">${escapeHtml(host.ip_or_hostname)}</p>
        </div>
        <span class="status ${escapeHtml(host.last_status)}">${escapeHtml(formatChecked(host))}</span>
      </div>
      <p class="muted">${escapeHtml(host.location || "No location")} · ${escapeHtml(host.device_type || "No device type")} · ${escapeHtml(host.model || "No model")}</p>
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

  board.innerHTML = groupedHosts(hosts)
    .map(([group, items]) => {
      const typeBlocks = groupedDeviceTypes(items)
        .map(([deviceType, typeHosts]) => {
          const key = deviceTypeKey(group, deviceType);
          const expanded =
            state.devicesView === "detail" || state.expandedDeviceTypes.has(key);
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
      return `<section class="group device-location"><h2>${escapeHtml(group)}</h2>${typeBlocks}</section>`;
    })
    .join("");
}

function catalogKeyToState(key) {
  return {
    locations: "locations",
    "device-types": "device_types",
  }[key];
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
  fillSelect(
    "config-location",
    state.meta.locations,
    selected.location ?? document.getElementById("config-location").value
  );
  fillDeviceTypeSelect(
    "config-device-type",
    selected.device_type ?? document.getElementById("config-device-type").value
  );
  fillSelect(
    "field-location",
    state.meta.locations,
    selected.location ?? document.getElementById("field-location").value
  );
  fillDeviceTypeSelect(
    "field-device-type",
    selected.device_type ?? document.getElementById("field-device-type").value
  );
  fillSelect(
    "discover-location",
    state.meta.locations,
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
  const current = select.value || "local";
  const sources = [{ id: "local", name: "Local network scan" }].concat(
    (state.integrations.saved || [])
      .filter((item) => item.discover && item.configured)
      .map((item) => ({ id: item.vendor, name: item.name }))
  );
  select.innerHTML = sources
    .map((item) => `<option value="${escapeHtml(item.id)}" ${item.id === current ? "selected" : ""}>${escapeHtml(item.name)}</option>`)
    .join("");
  if (![...select.options].some((option) => option.value === current)) {
    select.value = "local";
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

function renderCatalogs() {
  const mapping = {
    locations: state.catalogs.locations,
    "device-type-groups": visibleDeviceTypeGroups(),
  };
  Object.entries(mapping).forEach(([key, items]) => {
    const list = document.querySelector(`[data-catalog-list="${key}"]`);
    if (!items.length) {
      list.innerHTML = `<p class="muted">No options yet. Add the first one above.</p>`;
      return;
    }
    list.innerHTML = items
      .map(
        (item) => `
          <div class="catalog-item" draggable="true" data-sort-item data-sort-id="${item.id}">
            <span class="drag-handle" aria-hidden="true">⋮⋮</span>
            <span>${escapeHtml(item.name)}</span>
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
      const rows = items
        .map(
          (item) => `
            <div class="catalog-item" draggable="true" data-sort-item data-sort-id="${item.id}">
              <span class="drag-handle" aria-hidden="true">⋮⋮</span>
              <span>${escapeHtml(item.name)}</span>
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
      return `<section class="catalog-group${collapsed ? " collapsed" : ""}" draggable="true" data-sort-item data-sort-id="${groupId}" data-sort-list="device-types" data-sort-group="${escapeHtml(group)}"><h4><button type="button" class="catalog-collapse" data-collapse-group="${escapeHtml(group)}" aria-expanded="${collapsed ? "false" : "true"}" aria-label="${collapsed ? "Expand" : "Collapse"} ${escapeHtml(group)}">${collapsed ? "▸" : "▾"}</button><span class="drag-handle" aria-hidden="true">⋮⋮</span>${escapeHtml(group)} (${items.length})</h4><div class="catalog-group-items" data-sort-list="device-types" data-sort-group="${escapeHtml(group)}"${collapsed ? " hidden" : ""}>${rows}</div></section>`;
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
  return `
    <div class="config-device${discovered ? " discovered-device" : ""}" draggable="true" data-sort-item data-sort-id="${host.id}">
      <span class="drag-handle" aria-hidden="true">⋮⋮</span>
      <div class="config-device-body">
        <div class="config-device-line">
          <strong>${escapeHtml(host.name)}</strong>
          <span>${escapeHtml(host.ip_or_hostname)}</span>
          <span>${escapeHtml(host.device_type || "No device type")}</span>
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

function renderConfig() {
  renderCatalogs();
  fillCatalogDropdowns();
  if (!state.hosts.length) {
    configDeviceList.innerHTML = `<p class="muted">No devices saved yet.</p>`;
    return;
  }
  const groups = new Map();
  for (const host of state.hosts) {
    const location = host.location || "Unassigned";
    if (!groups.has(location)) groups.set(location, []);
    groups.get(location).push(host);
  }
  const locationOrder = (state.catalogs.locations || []).map((item) => item.name);
  configDeviceList.dataset.sortList = "location-groups";
  configDeviceList.innerHTML = [...groups.entries()]
    .sort(([a], [b]) => {
      const left = locationOrder.indexOf(a);
      const right = locationOrder.indexOf(b);
      return (left === -1 ? 999 : left) - (right === -1 ? 999 : right);
    })
    .map(([location, hosts]) => {
      const locationCollapsed = state.collapsedConfigLocations.has(location);
      const typeBlocks = orderedConfigDeviceTypes(hosts)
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
      return `
        <section class="config-location-group${locationCollapsed ? " collapsed" : ""}" draggable="true" data-sort-item data-sort-id="${escapeHtml(location)}" data-sort-location="${escapeHtml(location)}">
          <h4>
            <button type="button" class="catalog-collapse" data-collapse-location="${escapeHtml(location)}" aria-expanded="${locationCollapsed ? "false" : "true"}" aria-label="${locationCollapsed ? "Expand" : "Collapse"} ${escapeHtml(location)}">${locationCollapsed ? "▸" : "▾"}</button>
            <span class="drag-handle" aria-hidden="true">⋮⋮</span>
            ${escapeHtml(location)} (${hosts.length})
          </h4>
          <div class="config-location-devices" data-sort-list="config-device-types" data-sort-location="${escapeHtml(location)}"${locationCollapsed ? " hidden" : ""}>${typeBlocks}</div>
        </section>
      `;
    })
    .join("");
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
  return `${host.ip_or_hostname} · ${host.location || "No location"} · ${host.device_type || "No device type"}`;
}

function renderDiscoverDevice(host) {
  return `
    <article class="discover-result-row">
      <div>
        <strong>${escapeHtml(host.name)}</strong>
        <div class="muted">${escapeHtml(discoverIdentityLine(host))}</div>
      </div>
      <span class="muted">${host.added ? "Added" : "Already in inventory"}</span>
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
    return;
  }
  const listed = last.listed || [];
  summary.textContent = listed.length
    ? `Last fetch found ${listed.length} device${listed.length === 1 ? "" : "s"}.`
    : "The last fetch did not find any matching devices.";
  warning.hidden = !last.warning;
  warning.textContent = last.warning || "";
  list.innerHTML = listed.length
    ? listed.map((host) => renderDiscoverDevice(host)).join("")
    : `<p class="muted">No devices to list from the last fetch.</p>`;
}

function render() {
  renderDashboard();
  renderDevices();
  renderConfig();
  renderDiscoverResults();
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

function openDialog(host = null) {
  document.getElementById("dialog-title").textContent = host ? "Edit host" : "Add host";
  document.getElementById("host-id").value = host ? host.id : "";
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
  document.getElementById("delete-host-btn").hidden = !host;
  document.getElementById("form-error").hidden = true;
  methodsList.innerHTML = "";
  const methods = host?.connection_methods?.length
    ? host.connection_methods
    : [{ type: "ssh", target: host?.ip_or_hostname || "", label: "SSH" }];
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

async function refresh() {
  const [hosts, meta, catalogs, controller, discovery, integrations] = await Promise.all([
    api("/api/hosts"),
    api("/api/meta"),
    api("/api/catalogs"),
    api("/api/controller"),
    api("/api/discovery/settings"),
    api("/api/integrations"),
  ]);
  state.hosts = hosts;
  state.meta = meta;
  state.catalogs = catalogs;
  state.controller = controller;
  state.discovery = discovery;
  state.integrations = integrations;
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
document.querySelectorAll("[data-config-view]").forEach((button) => {
  button.addEventListener("click", () => setConfigView(button.dataset.configView));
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
  if (kind === "location-groups") {
    const locations = state.catalogs.locations || [];
    const ids = items.map((item) => {
      const match = locations.find((entry) => entry.name === item.dataset.sortId);
      return match ? match.id : null;
    });
    if (ids.some((id) => id == null)) {
      throw new Error("Could not save the location order");
    }
    for (const location of locations) {
      if (!ids.includes(location.id)) ids.push(location.id);
    }
    await api("/api/catalogs/locations/reorder", {
      method: "PUT",
      body: JSON.stringify({ ids }),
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
        : kind === "locations"
          ? (state.catalogs.locations || []).map((item) => item.id)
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

document.getElementById("view-config").addEventListener("change", async (event) => {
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
    return state.hosts.filter((host) => host.location === item.name).length;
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
      .map((entry) => entry.name)
      .filter((name) => name !== item.name);
    openReassignDialog({
      key,
      id: item.id,
      name: item.name,
      assignedTo: key === "device-type-groups" ? "device types" : "devices",
      replacements,
      usageCount,
    });
    return;
  }
  if (!window.confirm("Delete this option?")) return;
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
  const button = event.target.closest("button[data-dashboard-toggle]");
  if (!button) return;
  const hostId = Number(button.dataset.dashboardToggle);
  if (state.expandedHosts.has(hostId)) {
    state.expandedHosts.delete(hostId);
  } else {
    state.expandedHosts.add(hostId);
  }
  renderDashboard();
});
document.getElementById("dashboard-expand-btn").addEventListener("click", () => {
  const expandable = state.hosts.filter(dashboardExpandable);
  const allExpanded =
    expandable.length > 0 && expandable.every((host) => state.expandedHosts.has(host.id));
  state.expandedHosts = allExpanded ? new Set() : new Set(expandable.map((host) => host.id));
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
  if (!deviceTypes.length) {
    errorEl.hidden = false;
    errorEl.textContent = "Select at least one device type to import";
    return;
  }
  button.disabled = true;
  errorEl.hidden = true;
  try {
    const result = await api("/api/hosts/discover", {
      method: "POST",
      body: JSON.stringify({
        location,
        device_types: deviceTypes,
        use_controller: source !== "local",
        integration: source === "local" ? "" : source,
      }),
    });
    state.lastDiscover = result;
    await refresh();
    renderDiscoverResults();
    showToast(`Added ${result.added.length} device${result.added.length === 1 ? "" : "s"}`);
  } catch (error) {
    errorEl.hidden = false;
    errorEl.textContent = error.message;
  } finally {
    button.disabled = false;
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

resetConfigForm();
setAddDeviceFormVisible(false);
setIntegrationFormVisible(false);
setConfigView("locations");
setView("dashboard");
refresh().catch((error) => {
  dashboardList.innerHTML = `<div class="empty">${escapeHtml(error.message)}</div>`;
});
window.setInterval(() => {
  if (dragSession) return;
  refresh().catch(() => {});
}, 5000);
