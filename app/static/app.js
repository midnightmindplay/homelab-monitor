const state = {
  hosts: [],
  meta: { locations: [], hardware_types: [], tags: [], connection_types: [] },
  groupBy: "location",
  statusFilter: "all",
  query: "",
};

const board = document.getElementById("host-board");
const dialog = document.getElementById("host-dialog");
const form = document.getElementById("host-form");
const methodsList = document.getElementById("methods-list");
const toastEl = document.getElementById("toast");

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
      : detail || "Request failed";
    throw new Error(message);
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
      host.hardware_type,
      host.ip_or_hostname,
      ...(host.tags || []),
    ]
      .join(" ")
      .toLowerCase();
    return haystack.includes(query);
  });
}

function groupedHosts(hosts) {
  if (state.groupBy === "none") {
    return [["All hosts", hosts]];
  }
  const groups = new Map();
  for (const host of hosts) {
    const key = host[state.groupBy] || "Unassigned";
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

function render() {
  const hosts = filteredHosts();
  if (!state.hosts.length) {
    board.innerHTML = `<div class="empty">No hosts yet. Add your first machine to start organizing connections.</div>`;
    return;
  }
  if (!hosts.length) {
    board.innerHTML = `<div class="empty">No hosts match the current filters.</div>`;
    return;
  }

  board.innerHTML = groupedHosts(hosts)
    .map(([group, items]) => {
      const cards = items
        .map((host) => {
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
              <p class="muted">${escapeHtml(host.location || "No location")} · ${escapeHtml(host.hardware_type || "Unknown hardware")}</p>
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
        })
        .join("");
      return `<section class="group"><h2>${escapeHtml(group)}</h2><div class="cards">${cards}</div></section>`;
    })
    .join("");
}

function fillDatalist(id, values) {
  document.getElementById(id).innerHTML = values
    .map((value) => `<option value="${escapeHtml(value)}"></option>`)
    .join("");
}

function methodRow(method = { type: "ssh", target: "", label: "" }) {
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
    <button type="button" class="icon-btn" data-remove-method aria-label="Remove method">×</button>
  `;
  return row;
}

function openDialog(host = null) {
  document.getElementById("dialog-title").textContent = host ? "Edit host" : "Add host";
  document.getElementById("host-id").value = host ? host.id : "";
  document.getElementById("field-name").value = host?.name || "";
  document.getElementById("field-ip").value = host?.ip_or_hostname || "";
  document.getElementById("field-location").value = host?.location || "";
  document.getElementById("field-hardware").value = host?.hardware_type || "";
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
  const methods = [...methodsList.querySelectorAll(".method-row")]
    .map((row) => ({
      type: row.querySelector(".method-type").value,
      target: row.querySelector(".method-target").value.trim(),
      label: row.querySelector(".method-label").value.trim() || null,
    }))
    .filter((method) => method.target);
  return {
    name: document.getElementById("field-name").value.trim(),
    ip_or_hostname: document.getElementById("field-ip").value.trim(),
    location: document.getElementById("field-location").value.trim(),
    hardware_type: document.getElementById("field-hardware").value.trim(),
    tags: document
      .getElementById("field-tags")
      .value.split(",")
      .map((tag) => tag.trim())
      .filter(Boolean),
    connection_methods: methods,
  };
}

async function refresh() {
  const [hosts, meta] = await Promise.all([api("/api/hosts"), api("/api/meta")]);
  state.hosts = hosts;
  state.meta = meta;
  fillDatalist("location-options", meta.locations);
  fillDatalist("hardware-options", meta.hardware_types);
  render();
}

async function checkHost(id) {
  await api(`/api/hosts/${id}/check`, { method: "POST" });
  await refresh();
}

board.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const host = state.hosts.find((item) => String(item.id) === button.dataset.id);
  if (!host) return;
  const action = button.dataset.action;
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
});

document.getElementById("add-host-btn").addEventListener("click", () => openDialog());
document.getElementById("close-dialog-btn").addEventListener("click", () => dialog.close());
document.getElementById("cancel-dialog-btn").addEventListener("click", () => dialog.close());
document.getElementById("add-method-btn").addEventListener("click", () => {
  methodsList.appendChild(methodRow());
});
methodsList.addEventListener("click", (event) => {
  if (event.target.matches("[data-remove-method]")) {
    event.target.closest(".method-row").remove();
  }
});
methodsList.addEventListener("change", (event) => {
  if (!event.target.matches(".method-type")) return;
  const row = event.target.closest(".method-row");
  const target = row.querySelector(".method-target");
  const label = row.querySelector(".method-label");
  if (event.target.value === "ping") {
    target.placeholder = "address, e.g. 192.168.1.10 or 192.168.1.10:22";
    if (!target.value.trim()) {
      target.value = document.getElementById("field-ip").value.trim();
    }
    if (!label.value.trim()) {
      label.value = "Ping";
    }
  }
});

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

refresh().catch((error) => {
  board.innerHTML = `<div class="empty">${escapeHtml(error.message)}</div>`;
});
