# Homelab Monitor

Local web app for organizing homelab hosts by location or hardware type, storing connection methods, and running simple uptime checks.

## Architecture

- **FastAPI** serves a JSON API and a static frontend.
- **SQLite** stores hosts in `data/homelab.db`.
- The browser UI talks to `/api/*` for CRUD, grouping, and status checks.
- Status checks try TCP connect against ports inferred from the host address and connection methods, in parallel, then fall back to ping. **Check all** runs those probes concurrently.

### Data model

Each host stores:

| Field | Description |
| --- | --- |
| `name` | Display name |
| `location` | Site, rack, or room from the Config catalog |
| `device_type` | Device type from the Config catalog, organized into groups such as Network devices or Computer devices |
| `model` | Free-text model name |
| `source_node` | Source node name from a platform discovery, such as a Proxmox node |
| `source_id` | Source ID from a platform discovery, such as a Proxmox node ID or VM ID |
| `ip_or_hostname` | Primary address |
| `tags` | List of strings |
| `connection_methods` | List of `{type, target, label, poll_interval_seconds}` objects. Each method is polled on its own interval, in seconds |

`connection_methods.type` is typically `ssh`, `https`, `http`, `proxmox`, `rdp`, `vnc`, `smb`, `ping`, or `other`. `target` can be a hostname, `host:port`, or a full URL/URI. A `ping` method uses ICMP by default. If the target is an IP address with a port, that port is checked instead. A hostname uses ICMP only.

The database also keeps the latest check result: `last_status`, `last_checked_at`, `last_latency_ms`, and `last_check_detail`. Check history is stored for the device summary and for each connection method.

## Setup

Requires Python 3.12+ and `ping` on the host.

```bash
cd ~/projects/homelab-monitor
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
source .venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000).

The SQLite file is created automatically on first start.

## Using the UI

- Use the menu to switch between **Dashboard**, **Devices**, and **Config**.
- **Dashboard** shows a compact summary uptime bar for each device, with the device name, percent uptime, and last checked time. If any connection method is down while another is up, the summary turns yellow. Expand a device to hide the summary and see each connection method; a down method is shown in red.
- **Devices** groups inventory under large bold location headers, nests devices by device type, and has **Summary** and **Detail** views for those types. Device type names are bold and larger than the surrounding text. Summary shows each type with a device count and status. Detail, or clicking a type, shows the nested devices with connection actions and per-host checks.
- **Config** has a submenu for **Locations**, **Device types**, and **Devices**, with **Integrations** and **Discover** on the right. Only the form for the selected submenu button is shown. Drag entries up or down to rearrange locations, device type groups, device types within a group, location groups, device types within a location, and devices within a type.
- Use **Integrations** to save API connections for network controllers, platforms such as Proxmox VE, Nutanix, and VMware vSphere, and cloud monitoring services such as Datadog and Grafana Cloud. Saved connections appear as cards grouped by category. **+ Add integration** opens the provider form. **How to connect your API** opens that provider’s official documentation. **Test connection** checks the saved API. **Show saved API keys** lists every saved key, token, client secret, and password.
- Add location and device type options first. Device types are grouped, for example Network devices and Computer devices. Rearranging device type groups also reorders the device type headers below to match. Use the arrow on a group header to collapse or expand the types in that group. Each group header is white and bold, and shows the number of device types in that group, for example Network devices (3). Device types under a header line up with that header. Discovered is kept as an internal type for unclassified imports and is hidden from the Device types list and from device type dropdowns. The Add device form only allows those saved dropdown values. Model is a free-text field.
- If you delete a location, device type, or group that is still in use, a popup asks you to reassign those devices or types to another saved option first.
- Use **Devices** in Config to add more machines and edit or delete existing ones. **+ Add device** shows the add device form when pressed. Saved devices are grouped by location, with white bold larger location headers, then by device type under each location. Use the arrow on a location or device type header to collapse or expand that group. Collapsed headers still show the item count. Device types line up with the location header, and devices line up with the device type header. Drag a device type header to rearrange the types under that location. Device type headers use 14px white bold text. Each device uses 12px text, with the name in bold and the device type, address, and connection methods not bold. A device whose type is still Discovered is shown in red until that type is changed. In the edit host form, Discovered is shown in red bold text and is not offered as a selectable type. Each connection method has its own **Polling time** in seconds; hover the field to see that unit.
- Use **Discover** to import devices. Choose a location, a source, and the device types to import. The source can be a local network scan or a saved network or platform integration. **Fetch** imports only the selected types, skips devices already in inventory, and adds newly found addresses under Config Devices with a Ping method. After Fetch, Discover lists the devices found by that fetch. A Proxmox fetch lists each node, VM, or container with its ID and name. If the Proxmox token cannot list containers, Discover shows a warning that the token needs VM.Audit on /vms. Cloud monitoring connections stay on Integrations and are not used as discovery sources.
- The server polls each connection method on its own interval. **Check all** still runs an immediate check and adds a new sample to each uptime bar.
- HTTP/HTTPS/Proxmox buttons open in a new tab. **Ping** uses ICMP unless the target is an IP address with a port, and shows up/down plus latency. Other methods copy a connection URI to the clipboard. Use **Copy** on any method to copy its target.
- Changing a host address or connection methods clears the previous check result.

## API

- `GET /api/hosts` list hosts
- `POST /api/hosts` create a host
- `GET /api/hosts/{id}` fetch one host
- `PUT /api/hosts/{id}` update a host
- `DELETE /api/hosts/{id}` delete a host
- `POST /api/hosts/{id}/check` check one host
- `POST /api/hosts/{id}/tcp-ping` TCP ping a host, optionally with `{"target": "host:port"}`
- `GET /api/controller` read saved UniFi controller settings without returning secrets
- `PUT /api/controller` save the UniFi controller URL, API key, or local login
- `POST /api/controller/test` read adopted devices and clients from the UniFi controller
- `GET /api/discovery/vendors` list supported integration providers and their API form fields
- `GET /api/integrations` list integration categories, the provider catalog, and saved connections without returning secrets
- `GET /api/integrations/{vendor}` read one saved integration without returning secrets
- `PUT /api/integrations/{vendor}` save one integration’s API connection fields
- `POST /api/integrations/{vendor}/test` test one saved integration
- `GET /api/discovery/settings` read the selected vendor and saved connection fields without returning secrets
- `GET /api/discovery/keys` list every saved vendor API key and other secret connection field
- `PUT /api/discovery/settings` save the selected vendor and its API connection fields
- `POST /api/discovery/test` read devices from the selected vendor API
- `POST /api/hosts/discover` scan the local network, or read a saved integration when `integration` is set, and add devices matching the selected types
- `POST /api/hosts/check` check every host
- `GET /api/meta` configured locations, device types, tags, and connection types
- `GET /api/catalogs` list location, device type group, and device type options
- `POST /api/catalogs/{locations|device-type-groups|device-types}` add a catalog option
- `PUT /api/catalogs/{kind}/reorder` save a new order for locations, device type groups, or device types in a group
- `PUT /api/hosts/reorder` save a new device order within a location
- `PUT /api/catalogs/device-types/{id}` move a device type to another group
- `DELETE /api/catalogs/{kind}/{id}` delete a catalog option. If it is still assigned, pass `reassign_to` to move those assignments first.
