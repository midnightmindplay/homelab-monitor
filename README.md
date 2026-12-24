# Homelab Monitor

This is a Vibe coded app I built to help me monitor multiple locations for Network, servers and other devices.  I will be building more and publishing more.  If you like it, it updates easily.

Local web app for organizing homelab hosts by location or hardware type, storing connection methods, and running simple uptime checks.

Version **1.2** is the current release. After install, open Help from the sign-in screen or the app header for the same user guide in the browser.

## Getting started

Use this path after Homelab Monitor is installed and running. Install steps are in [Setup](#setup). End-user configuration follows the order below.

### First: open the app and create the admin account

1. From a browser on the same network, open `http://<container-ip>:8000`. On the machine that runs the app, you can also use [http://127.0.0.1:8000](http://127.0.0.1:8000).
2. The first visit shows **Create the first account**. Choose a username and password. That first account is an **Admin**.
3. Save the recovery code when it appears. It is shown only once, and it is the only way to reset a forgotten password.
4. Sign in. The Dashboard shows **Version 1.2** under Homelab Monitor.

`install.sh` does not create an application user, and the app has no default username or password.

### Next: build the catalogs

5. Open **Config → Locations**. Add each site first, such as Loc 1. Then add sublocations under that site, such as Loc 1 Office, then Rack 1. Nested locations can go as many layers as you need.
6. Open **Config → Device types**. Add a group on the left, such as Network devices or Computer devices, then add types on the right, such as Switch, Access point, Firewall, or Server, and choose the group.
7. Drag catalog entries to set the order you want on Dashboard, Devices, and Config.

Locations and device types must exist before you can save a device by hand. Discover can create missing device types when it imports.

### Next: connect controllers, then add devices

8. Open **Config → Integrations**. Press **+ Add integration**, choose the provider, save the API connection, and press **Test connection**. Save UniFi before you rely on Topology switch ports, uplinks, or device icons. Use **How to connect your API** for that provider’s official documentation.
9. Add devices in one of these ways:
   - **Config → Discover**: choose a location, a source, and the device types to import. Press **Fetch**, review the results, then **Add selected**.
   - **Config → Devices**: press **+ Add device**, fill in name, address, location, device type, and connection methods, then save.
10. If Discover imported a device as **Discovered**, edit it and choose the real device type. Those rows stay red until the type is changed.
11. Give each device the connection methods you want checked, such as Ping, HTTPS, SSH, or Proxmox. Each method has its own polling time in seconds.

### Next: confirm status, then keep the layout

12. Open **Dashboard** and press **Check all**. Confirm that devices show up, warning, down, or unknown.
13. Open **Topology** to see the network map from the firewall to switches, then access points and servers.
14. Arrange Dashboard, Topology, Devices, and Config the way you want, then press **Save view**. You can save more than one named view for a screen and choose a default for the next login.
15. Optional: open **Config → Users** to add another Admin or a View only account. Save each new recovery code.

After that, use Dashboard and Topology for day-to-day status, Devices for inventory actions, and Config when you add locations, devices, integrations, or users.

## Release notes

These notes are shown on **Config → Update** when a newer release is available. Keep each heading, and write `None.` under a heading when that category has no changes.

### New functionality

- Nest locations as many layers as needed, such as Loc 1 → Loc 1 Office → Rack 1, and reuse a sublocation name under a different parent.
- Map the network on Topology from the firewall to switches, then access points and servers.
- Filter Topology by location and device type, and switch the map between horizontal and vertical layout.
- Show UniFi device icons on Config Devices and Topology when a UniFi integration is saved.
- Save more than one named view for each screen, and choose which saved view is the default.
- Rename every location, device type group, or device type in a list with **Edit**, then **Save**.

### Added user documentation

- Add a Getting started path with the first sign-in steps and the next configuration steps for locations, device types, integrations, devices, checks, and saved views.
- Document Version 1.2 new functionality, GUI changes, and security updates.
- Refresh Help and the README for nested locations, Topology, UniFi icons, named views, bulk rename, integrations, Discover, users, and updates.
- Document TLS verification behavior and the `HOMELAB_TLS_VERIFY`, `HOMELAB_TLS_INSECURE`, and `HOMELAB_TRUST_PROXY` overrides.

### GUI changes

- Add a Topology screen with horizontal or vertical layout, location trees, device-type filters, status halos, and device details.
- Show nested locations as collapsible trees on Config, Devices, Dashboard, and Topology.
- Group Dashboard devices into boxed top-level location sections.
- Show UniFi icons on Config Devices and Topology, and refresh them when the page loads.
- Save more than one named view per screen, and choose which saved view is the default.
- Rename every location, device type group, or device type in a list with **Edit**, then **Save**.

### Security updates

- Pin Starlette to 1.11.2.
- Block cross-origin API writes, add a Content-Security-Policy, and ignore `X-Forwarded-Proto` unless `HOMELAB_TRUST_PROXY=1` is set.
- Limit outbound controller and update responses, refuse HTTPS-to-HTTP redirects, and block cloud metadata addresses.
- Rate-limit signed-in password changes.
- Harden the systemd service with `NoNewPrivileges`, `PrivateTmp`, and related process restrictions.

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
| `location` | Full path of a site, room, rack, or other nested place from the Config catalog, such as Loc 1 / Rack 1 |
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

Choose one install path:

- **Helper script:** run `proxmox/homelab-monitor.sh` on the Proxmox VE host. It creates the LXC and installs Homelab Monitor in one pass.
- **Your own container:** create the LXC yourself, then run `install.sh` inside that container.

Both paths end at the same first-account screen in the browser. After that screen, continue with [Getting started](#getting-started).

### Install on Proxmox VE with the helper script

Use this path to create a new Homelab Monitor container on Proxmox VE. Run the helper as root on the Proxmox host, not inside an existing container.

1. Open the Proxmox VE host shell.
2. Copy this repository onto the host, or clone it:

```bash
apt-get update
apt-get install -y git
git clone https://github.com/midnightmindplay/homelab-monitor.git
cd homelab-monitor
```

The repository is public, so this clone does not need a GitHub sign-in.

3. Run the helper:

```bash
bash proxmox/homelab-monitor.sh
```

The helper asks for the container ID, hostname, storage, bridge, CPU, memory, disk, network mode, HTTP port, Git repository, and container root password. It then:

- Downloads the Ubuntu 24.04 LXC template if it is not already on the host
- Creates and starts the container
- Clones or copies this project into the container
- Installs Git and the other required packages
- Runs `install.sh`
- Starts `homelab-monitor.service`

When it finishes, open `http://<container-ip>:8000` from a browser on the network. The first visit asks you to create the first admin account.

If you already have a local copy of this project, set `HOMELAB_SOURCE_DIR` to that directory before running the helper.

The helper script is `proxmox/homelab-monitor.sh`. Its header names the GitHub author as `midnightmindplay`.

### Create your own container, then install

Use this path if you want to set up the LXC yourself, then install Homelab Monitor inside it. Skip the helper script. Create the container in the Proxmox VE web UI, or use any Ubuntu or Debian LXC you already have.

1. In the Proxmox VE web UI, open the node storage that holds container templates, usually **local**. Choose **CT Templates**, then **Templates**, and download **ubuntu-24.04-standard**.
2. Choose **Create CT**.
   - Set the hostname, for example `homelab-monitor`.
   - Set a root password, or add an SSH public key.
   - Select the Ubuntu 24.04 template.
   - Give the container at least 8 GB disk, 1 CPU core, and 1024 MB memory. 2048 MB is more comfortable.
   - Attach the network to the LAN bridge, usually `vmbr0`. Use DHCP, or set a free static address, gateway, and DNS.
   - Enable **Start at boot**.
3. Start the container and open its console, or SSH in as `root`.
4. Install Git, then copy this repository onto the container:

```bash
apt-get update
apt-get install -y git
git clone https://github.com/midnightmindplay/homelab-monitor.git
cd homelab-monitor
```

The repository is public, so this clone does not need a GitHub sign-in.

5. Run the installer as root from the project directory:

```bash
bash install.sh
```

The installer asks for:

- Container hostname
- Install directory, default `/opt/homelab-monitor`
- HTTP port, default `8000`
- Listen address, default `0.0.0.0`
- Whether to copy an existing inventory database, default no
- Whether to enable auto-reload, default no
- Whether to start the service now, default yes

It then installs Python 3, `pip`, `venv`, `ping`, `rsync`, `curl`, and CA certificates, copies the application, creates the virtualenv, installs the Python packages from `requirements.txt`, and enables `homelab-monitor.service` so the app starts after boot. Leave the listen address as `0.0.0.0` so other browsers on the network can open the app.

6. If the container firewall is enabled in Proxmox, allow TCP port `8000`.
7. From a browser on the same network, open `http://<container-ip>:8000`.

For an unattended install:

```bash
HOMELAB_NONINTERACTIVE=1 HOMELAB_HOSTNAME=homelab-monitor HOMELAB_PORT=8000 bash install.sh
```

Optional unattended flags: `HOMELAB_INSTALL_DIR`, `HOMELAB_BIND`, `HOMELAB_COPY_DB=1`, `HOMELAB_RELOAD=1`, and `HOMELAB_START=0`.

### First sign-in

`install.sh` does not create an application user. After the service starts, the first browser visit shows **Create the first account**. Choose a username and password there. That first account is an **Admin**. The app then shows a recovery code once. Save that code; it is the only way to reset a forgotten password.

Keep first-user creation on that screen. Each install then gets its own admin password, the recovery code can be shown once in the browser, and the installer does not need a default password.

After the first account exists, later visits show the sign-in screen.

### Existing LXC install

If the Ubuntu or Debian container already exists, start at step 3 of **Create your own container, then install**. Copy this repository onto the container and run `bash install.sh` as root. The helper script is not required.

### Local Python setup

Requires Python 3.12+ and `ping` on the host.

```bash
cd ~/projects/homelab-monitor
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Version and updates

The installed version is stored in the `VERSION` file and shown on the Dashboard under Homelab Monitor. Homelab Monitor checks GitHub for the latest release of `midnightmindplay/homelab-monitor`. If a newer release exists, the Dashboard shows a white 10px message at the bottom, and Config shows an **Update** button for admins. The **Update** button appears only when a newer release is available.

The instance checks for an update by:

1. Reading the local `VERSION` file.
2. Asking the GitHub API for the latest release.
3. If no release exists yet, asking GitHub for tags and using the highest version tag.
4. Comparing that version with the installed version.

The inventory database in `data/` is kept during an update.

Homelab Monitor verifies TLS certificates for public HTTPS APIs. Private LAN addresses, such as a UniFi gateway or Proxmox host, still allow the self-signed certificates those devices usually present. Set `HOMELAB_TLS_VERIFY=1` to verify every certificate, or `HOMELAB_TLS_INSECURE=1` to skip verification for every outbound HTTPS request. If a reverse proxy terminates HTTPS in front of Homelab Monitor, set `HOMELAB_TRUST_PROXY=1` so the session cookie can be marked Secure.

To publish a release:

1. Change `VERSION` to the new version, for example `1.3`.
2. Update the **Release notes** section at the top of this README. Keep the headings **New functionality**, **Added user documentation**, **GUI changes**, and **Security updates**.
3. Commit and push that change.
4. Create a GitHub release whose tag matches the version, for example `v1.3`.

```bash
gh release create v1.3 --title "v1.3" --notes "Homelab Monitor 1.3"
```

On an installed container, apply a release with:

```bash
update
```

The same update can be started from **Config → Update** when a newer release is available. That screen shows the release notes in a scrollable panel so an admin can decide whether to update. The **Update** button appears only when a newer release is available.

## Run

```bash
source .venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) on this machine. From another browser on the network, open `http://<this-host-ip>:8000`, for example `http://192.168.1.251:8000`. `--host 0.0.0.0` is required for that LAN access. User documentation is available from **Help** on the sign-in screen and in the app header, or at [http://127.0.0.1:8000/help](http://127.0.0.1:8000/help). Each time the service starts, Help is refreshed with this install’s machine name, full name, IP addresses, and access URLs.

The SQLite file is created automatically on first start.

The first visit asks you to create a username and password. That first account is an **Admin**. After that, Homelab Monitor shows a login screen. **Forgot password** sits under the password field and resets the password with the recovery code shown when the account was created. Save that recovery code; it is shown only once, and a new code is issued after a reset. Admins manage accounts under **Config → Users**: the user list is at the top, **Add users** opens a window for username, password, and role, and one selected user can get a new password without entering the current password or be deleted with **Delete user** beside **Change password**. The signed-in account and the last admin account cannot be deleted. Deleting a user removes that account from the database, including sessions and saved view settings. **Admin** can use every screen. **View only** can open the Dashboard, Topology, and Config. Layout, filters, collapsed groups, and other screen choices can be changed while using the app. **Save view** sits next to Config and stores named choices for the current screen. You can save more than one view for a screen and choose which saved view is the default, so the next login opens each screen with that default view. The signed-in name appears above **Log out** as `User:` followed by the username.

## Using the UI

- Use the top menu to switch between **Dashboard**, **Topology**, **Devices**, and **Config**. View only accounts see Dashboard, Topology, and Config. **Save view** sits next to Config. **Help** opens the user guide.
- **Topology** maps the network from the firewall to switches, then access points and servers. The map starts left to right. Press **Vertical** on the right of the Location row to stack the map from top to bottom. When the map is vertical, that button says **Horizontal**. Each device is a square that shows the port and speed, then the UniFi icon, role, name, IP address, and latency. Lines connect each square to the device it depends on. A warning device blinks a yellow halo, and a down device blinks a red halo. Click a square to open the UniFi icon for that device and a list of dependencies, colored by status. When the page loads, UniFi icons are polled in the background. An image is replaced only when it does not match the one already stored. The upstream connection appears on the same line as the device name, above the details on the right. Press **Devices** next to **Location** to open a dropdown of every device type and choose which types the network map shows. Only the selected device types stay on the map. Press **Location** under the Topology description to choose any combination of locations to show. The location list opens beside the network map, and the map moves to the side. Each checkbox shows the location name, and a 90-degree line connects each parent location to its sublocations. Turning off a location also turns off every sublocation under it. You can then turn individual sublocations back on. If a parent location is turned off, devices on downstream connections in a selected location stay visible, along with the path that connects them. Workstations, printers, and other end-user devices are omitted.
- **Dashboard** shows the installed version under Homelab Monitor. When a newer GitHub release is available, a white 10px message at the bottom of the Dashboard says an update is available. The header, Uptime summary, and layout controls stay frozen at the top of the screen while the device list scrolls. It shows **Uptime** at the top of the screen between Homelab Monitor and Dashboard, with the device count in white, the up count in green, warnings in green when zero or yellow and bold when not zero, and down in green when zero or red and bold when not zero. Each top-level location is shown as one boxed section that contains every nested location and device under it. It groups devices under location headers and shows one compact line per device, with the device name, percent uptime, summary uptime bar, and last checked time. Use the arrow on a location header to collapse or expand that group. If any device in a location is down or warning, the location header turns red and lists the problem device names next to the location name and count. Choose a layout: **Cards** for location cards, **Wall** for large status tiles grouped by top-level location with the full location path on each tile, **List** for the summary strip and device rows, or **Split** for location cards beside the selected location. Dashboard location paths use a bullet between each parent and child, such as Loc 1 • Loc 1 Office • Rack 1. On Wall and Cards, a down device turns only that device red, and a warning turns only that device yellow. Click a device on any Dashboard layout to open that device on Devices in Detail view, with a shadow around the device box in its current status color. Choose **Collapsed**, **Detail**, or **Expanded** to show location health, one line per device, or every connection method. On Cards and Wall, Collapsed hides the devices in each box and shows only that location summary. **Split screen** sits next to **Expand all** and shows the Dashboard on the left with Topology on the right. If any connection method is down while another is up, the summary turns yellow. Expand a device to hide the summary and see each connection method; a down method is shown in red.
- **Devices** groups inventory under large bold location headers, nests devices by device type, and has **Summary** and **Detail** views for those types. When Group by is Location, the top-level location is shown first, with sublocations nested under it. Use the arrow on a location header to collapse or expand every device under that location. The header and Devices toolbar stay frozen at the top of the screen while the device list scrolls. Device type names are bold and larger than the surrounding text. Summary shows each type with a device count and status. Detail, or clicking a type, shows the nested devices with connection actions and per-host checks.
- **Config** shows an **Update** button when a newer release is available. Admins can open that panel and press **Update now**. The header, the Config title and intro under Homelab Monitor, and the Locations / Device types buttons stay frozen at the top of the screen while the selected form scrolls. **Save view** sits next to Config in the top menu. Those buttons sit directly under the divider below the Config intro. It has a submenu for **Locations**, **Device types**, and **Devices**, with **Integrations** and **Discover** on the right. Only the form for the selected submenu button is shown. Drag entries up or down to rearrange locations, device type groups, device types within a group, location groups, device types within a location, and devices within a type.
- Use **Integrations** to save API connections for network controllers, platforms such as Proxmox VE, Nutanix, and VMware vSphere, and cloud monitoring services such as Datadog and Grafana Cloud. Saved connections appear as cards grouped by category. **+ Add integration** opens the provider form. **How to connect your API** opens that provider’s official documentation. **Test connection** checks the saved API. **Show saved API keys** lists every saved key, token, client secret, and password.
- Add location and device type options first. Locations are an expanding tree: add a site, then add sublocations under it for as many layers as needed, for example Loc 1 → Loc 1 Office → Rack 1. Use the arrow to expand or collapse a branch, and use the move list to nest an existing location under another one. Press **Edit** next to **Add location** to rename every location in the list. The button then says **Save**; press Save to keep the changes. A sublocation name can be reused under a different parent, for example Loc 1 / Rack 1 and Sta51 / Rack 1. Names still need to be unique among locations that share the same parent. Device lists, dropdowns, and Dashboard groups use the full location path so those repeated names stay distinct. On Device types, groups sit on the left half of the screen and device types sit on the right. Press **Edit** beside Device type groups or Device types to rename every name in that list. The button then says **Save**; press Save to keep the changes. Device types are grouped, for example Network devices and Computer devices. Rearranging device type groups also reorders the device type headers below to match. Use the arrow on a group header to collapse or expand the types in that group. Each group header is white and bold, and shows the number of device types in that group, for example Network devices (3). Device types under a header line up with that header. Discovered is kept as an internal type for unclassified imports and is hidden from the Device types list and from device type dropdowns. The Add device form only allows those saved dropdown values. Model is a free-text field.
- If you delete a location, device type, or group that is still in use, a popup asks you to reassign those devices or types to another saved option first. Deleting a location that has sublocations moves those sublocations up one level.
- Use **Devices** in Config to add more machines and edit or delete existing ones. **+ Add device** shows the add device form when pressed. Saved devices are grouped by location, with white bold location headers at 16px, then by device type under each location. The top-level location is shown first, and each sublocation is nested and indented under its parent. Use the arrow on a location or device type header to collapse or expand that group. Collapsing a location hides every device under that location and its sublocations. Collapsed headers still show the item count. Device types line up with the location header, and devices line up with the device type header. Drag a device type header to rearrange the types under that location. Device type headers use 14px white bold text. Each device uses 12px text, with the name in bold and the device type, address, and connection methods not bold. A device whose type is still Discovered is shown in red until that type is changed. When UniFi is connected, each matched device or client shows its UniFi icon. When the page loads, those icons are polled in the background. An image is replaced only when it does not match the one already stored. In the edit host form, Discovered is shown in red bold text and is not offered as a selectable type. Each connection method has its own **Polling time** in seconds; hover the field to see that unit.
- Use **Discover** to import devices. Choose a location, a source, and the device types to import. Source starts on **Select…** so Discover does not query the firewall until a source is chosen. The source can be a local network scan or a saved network or platform integration. When Local network scan is selected, Discover queries DHCP scopes from every saved firewall integration that can provide them, including UniFi, Fortinet, MikroTik, Meraki, and Omada, and fills the IP range fields with those CIDR networks. Use **+** to add another range. Fetch requires at least one CIDR range and scans only those ranges. Device types to import include Switch, Access point, Firewall, Computer, VM, Phone, IoT node, and Other. **Select all** checks every type; the same button becomes **Clear all** when every type is already selected. **Fetch** lists matching devices and does not add them yet. While Fetch is running, a progress notice under the button shows that the scan is still working. Select the results to add, or click a result to configure its name, type, location, and connection methods first. **Add selected** then adds only the chosen devices under Config Devices. **Clear** removes the fetch results from the list without changing inventory. Fetch results show only devices that are not already in inventory. A Proxmox fetch lists each node, VM, or container with its ID and name. If the Proxmox token cannot list containers, Discover shows a warning that the token needs VM.Audit on /vms. Cloud monitoring connections stay on Integrations and are not used as discovery sources.
- The server polls each connection method on its own interval. **Check all** still runs an immediate check and adds a new sample to each uptime bar.
- HTTP/HTTPS/Proxmox buttons open in a new tab. **Ping** uses ICMP unless the target is an IP address with a port, and shows up/down plus latency. Other methods copy a connection URI to the clipboard. Use **Copy** on any method to copy its target.
- Changing a host address or connection methods clears the previous check result.

## API

These routes are public: `GET /api/health`, `GET /api/auth/status`, `POST /api/auth/setup`, `POST /api/auth/login`, and `POST /api/auth/forgot`. Every other API route needs a signed-in session cookie.

- `GET /api/version` read the installed version
- `GET /api/update` check GitHub for a newer release
- `POST /api/update` install the newer release as an admin and restart the service
- `GET /api/auth/status` report whether setup is required and whether the browser is signed in
- `POST /api/auth/setup` create the first user
- `POST /api/auth/login` sign in with a username and password
- `POST /api/auth/forgot` reset a password with the account recovery code
- `POST /api/auth/logout` end the current session
- `GET /api/auth/me` read the signed-in user
- `POST /api/auth/password` change the signed-in user’s password
- `GET /api/users` list users
- `POST /api/users` create another user with an `admin` or `view` role and return a recovery code
- `PUT /api/users/{id}/password` set a new password for one user without the current password
- `DELETE /api/users/{id}` delete one user, except the signed-in account and the last admin. This removes the account, password and recovery hashes, sessions, and saved view settings.
- `PUT /api/auth/view` save the signed-in user’s view configuration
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
- `GET /api/discovery/networks` list the local private IPv4 CIDR ranges detected on this host
- `GET /api/discovery/dhcp-scopes` query DHCP scopes from every saved firewall integration that can provide them
- `GET /api/integrations` list integration categories, the provider catalog, and saved connections without returning secrets
- `GET /api/integrations/{vendor}` read one saved integration without returning secrets
- `PUT /api/integrations/{vendor}` save one integration’s API connection fields
- `POST /api/integrations/{vendor}/test` test one saved integration
- `GET /api/discovery/settings` read the selected vendor and saved connection fields without returning secrets
- `GET /api/discovery/keys` list every saved vendor API key and other secret connection field
- `PUT /api/discovery/settings` save the selected vendor and its API connection fields
- `POST /api/discovery/test` read devices from the selected vendor API
- `POST /api/hosts/discover` scan the given local CIDR ranges, or read a saved integration when `integration` is set, and list devices matching the selected types without adding them
- `POST /api/hosts/discover/import` add the selected fetch results after any configuration changes
- `POST /api/hosts/check` check every host
- `GET /api/meta` configured locations, device types, tags, and connection types
- `GET /api/catalogs` list location, device type group, and device type options
- `POST /api/catalogs/{locations|device-type-groups|device-types}` add a catalog option. Locations can include `parent_id` to nest under another location.
- `PUT /api/catalogs/{kind}/reorder` save a new order for locations, device type groups, or device types in a group. Location reorder can pass `siblings_only` and `parent_id` to reorder one branch.
- `PUT /api/catalogs/locations/{id}` move a location under another location, or to the top level
- `PUT /api/hosts/reorder` save a new device order within a location
- `PUT /api/catalogs/device-types/{id}` move a device type to another group
- `DELETE /api/catalogs/{kind}/{id}` delete a catalog option. If it is still assigned, pass `reassign_to` to move those assignments first.
