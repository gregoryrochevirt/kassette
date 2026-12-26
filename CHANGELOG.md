# Changelog

All notable changes to kassette are listed here. Format: [Keep a Changelog](https://keepachangelog.com/), versions:
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.3.0] - 2026-12-26

Application backup, following the backup standard shared by the applications of the project. The backup file is
not the configuration file: the configuration describes an installation, the backup puts the appliance back exactly
in its state.

### Added
- **Application backup** (`.kbak`): complete configuration with the real cartridge positions, barcodes, serial
  numbers, import/export station, iSCSI targets (IQN, ACL, CHAP secrets), mhVTL files, accounts, TOTP secrets, API
  tokens, session key, HTTPS certificate and key, audit log, alert / update / backup state, scheduled backup settings.
  Cartridge data left out by default, option **Include the cartridge data**. Shared format: readable header, tar +
  zstd, AES-256-GCM, scrypt key from a passphrase, manifest with SHA-256 of every item (module
  `kassette/appbackup.py`, identical in kbmc and kigrate).
- **Administration > Application backup** page (English / French, light / dark): status, back up now, scheduled
  backup (daily 02:00 by default or weekly, retention 14 files by default) to SMB 2/3, NFS v3 (libnfs, no mount) or
  SFTP, **Test the destination**, local files (download, restore, delete), files on the destination, restore of an
  uploaded file. Last success and failure on the dashboard; failure in the audit log, syslog and alerts (e-mail).
- **Restore**: application, version, passphrase and integrity checked, preview, TOTP code or password asked, current
  state backed up automatically first, mhVTL services stopped, state put back, cartridges recreated (blank with the
  same barcodes, or with their data), libraries and iSCSI export restarted. Network address of the backup taken only
  on request.
- **First start wizard**: **Restore a backup** from the first screen (enrolment code or OVF account, file from the
  computer or from a share); new **Scheduled backup** step (daily 02:00 proposed) before Done.
- API `/api/v1/appbackup` (`settings`, `test`, `destination`, `run`, `files/<name>`, `upload`, `preview`, `restore`)
  and `/api/v1/setup/restore/…`; every action in the audit log.
- Ports page: outbound flows of the backup destinations (445/TCP, 111/TCP + mountd + 2049/TCP, 22/TCP).
- Package dependencies: `smbclient`, `libnfs14`, `sshpass`, `openssh-client`, `python3-zstandard`, `zstd`.

## [0.2.1] - 2026-12-26

Ports page aligned on the section shared by all the applications of the project: the diagram carries the
information, the table only what a firewall administrator needs.

### Changed
- **Ports** page (interface, `docs/ports.md`, `docs/ports.en.md`, standalone `docs/ports.html`): diagrams in the style
  of a network topology view, one tab per way of deploying (single network; firewall in front of administration, iSCSI
  staying in the backup zone; optional external services), each flow an arrow labelled `443/TCP` starting from the
  side that opens the connection (TCP solid, UDP dashed, dashed badge: optional), product logos (Veeam, Keycloak,
  GitHub; Simple Icons, CC0) and pictograms; light and dark themes, English and French.
- Flow table reduced to three columns, Source → Destination | Port | Protocol, with an "optional" badge, a short note
  only where needed and a **Copy** button. Every flow keeps its port and protocol.
- Single source `tools/docs/ports_data.py`, rendered by the shared component (`tools/docs/ports_schema.py`,
  `ports-view.js`) into the docs and into `static/ports-data.js` + `static/ports.css` (separate style sheet, the
  interface keeps its `style-src 'self'` policy).
- **About** page: trademark notice for the names and logos shown.

### Removed
- Ready-to-copy firewall commands (appliance nftables, nftables between zones, Windows firewall rule) from the Ports
  page and the docs: the shipped appliance firewall is unchanged (`packaging/debian/kassette.nft`).
- `kassette/ports.py`, `tools/docs/ports.py`, `docs/kassette-ports.html`, `docs/schemas/ports-*.svg`,
  `static/ports-schemas.js` and the `/api/ports` route (the page reads the static data).

## [0.2.0] - 2026-12-26

Administrator access aligned on the rule shared by the appliances of the project (kstore 1.7.4 is the reference),
and administration aligned on the common administration standard of the local applications (sidebar, roles,
Keycloak, Active Directory, API tokens, updates, alerts, syslog).

### Added
- **First start wizard**: card with the steps Enrolment code → Administrator account → Two-factor authentication →
  Machine → Central access → Done (only the steps that apply, numbered in sequence; green tick once passed),
  language and theme selectors in the card header. API `/api/v1/setup/status`, `start` (`{code}` returns a session),
  `account`, `totp`, `machine`, `access`, `finish`; the former combined form is still accepted.
- **Sidebar navigation**: Tape library group (Dashboard, Libraries, Command log), then Administration in the order of
  the standard: Access & security, Settings, System, Updates, Configuration, Alerts, Logs, Audit log, Ports; About at
  the foot. Lucide icons (ISC, `static/icons.svg`, `vendor/lucide/LICENSE`).
- **User menu**: My account, Language, Theme (Automatic / Light / Dark), About, Sign out (`kassette.lang` /
  `kassette.theme` in the browser, former keys migrated).
- **Roles** Reader / Operator / Administrator on every API route (HTTP 403, key `acces.role`); entries and buttons
  outside the role are hidden.
- **Access & security** page: Keycloak (OIDC, authorization code with PKCE, ID token checked against the JWKS,
  audience, issuer and nonce; groups claim mapped to roles, defaults `dl-kassette-fc` / `-rw` / `-ro`), Active
  Directory (LDAPS only, server pool, bind account, recursive group lookup, optional CA certificate), additional
  local accounts with their role and own TOTP, API tokens (`kst_…`, shown once, SHA-256 stored, role, expiry,
  revocation, `Authorization: Bearer`), maintenance SSH keys of the `kassette-ops` account. Test buttons for Keycloak
  and AD.
- **Settings** page (iSCSI export) and **System** page with the Machine, Machine settings, Network, HTTPS certificate
  (regenerate the self-signed one or import a PEM certificate and key, key/certificate match checked) and Power
  cards.
- **Updates** page: GitHub release (default), GitLab release, HTTP(S) `latest.json` or uploaded `.deb`; checked on
  request only; SHA-256 required; installed by the root engine outside the kassette services (`systemd-run`),
  without dpkg questions (locally modified configuration files kept), log shown in the page. The release assets now include `kassette_<version>_all.deb`.
- **Alerts** page: e-mail when a problem appears and when it is resolved (checked every minute: mhVTL daemons, iSCSI
  export, engine, cartridge disk space, audit chain, certificate expiry, available update), daily or weekly report;
  SMTP relay, Gmail (app password), Microsoft 365 and Outlook.com (password or OAuth 2.0 device code flow); test
  e-mail.
- **Logs** page: remote syslog through rsyslog (UDP, TCP or TLS, RFC 5424, minimum severity, test message) and
  support bundle (`tar.gz`).
- **Audit log** page: method (local, oidc, ad, token, console) and result of every entry, filters All / Successful /
  Failures / Changes / Sign-ins, chain check.
- Configuration file sections `access`, `alerts`, `syslog`, `updates` (secrets encrypted like the others).
- Package dependencies: `python3-ldap3`, `python3-jwt`, `rsyslog`, `rsyslog-gnutls`.
- Ports page: outgoing HTTPS 443, LDAPS 636, SMTP 25/465/587, syslog 514/6514.
- OVF properties `kassette.hostname`, `ntp`, `ip`, `gateway`, `dns`, `domain`, `admin_user` (default
  `kassette-admin`), `admin_password` (password type), `admin_totp` (boolean, unchecked), in the categories System,
  Network and Administrator account, followed by `kassette.config` and `kassette.passphrase` (Configuration file).
  French labels and descriptions with `ovf:msgid`, English text in `<Strings xml:lang="en-US">` (the ProductSection
  of the exported descriptor is rewritten by `tools/vsphere.py export-ova`). Read on first boot when no
  configuration file is given; a host name with a domain sets the DNS search domain and goes into the certificate.
- Optional two-factor authentication: account created with or without TOTP (OVF property, **Enable two-factor
  authentication (TOTP)** box of the enrolment page, unchecked by default); sign-in with the password only when it is
  off; sensitive actions then ask for the account password. `admin.totp` in the configuration file (default `true`).
- **Enable two-factor authentication** screen: server-side SVG QR code (python3-qrcode, `border=2`, required), secret
  in groups of 4 with its help text, collapsed `otpauth://` URI.
- **My account** (user menu): change the password, enable two-factor authentication (password, QR code, code),
  disable it (valid code required). An OVF password triggers an offer to change it at the end of the first start
  wizard, after **Done** (not blocking).
- Console account `kassette-ops`: takes the `kassette.admin_password` value on first boot; `sudo` limited to
  `/usr/sbin/kassette-ctl` (`/etc/sudoers.d/kassette-ops`, shipped by the package); removed from the `sudo` group and
  left without password when sealing the OVA.
- `kassette-ctl enroll-code [--new]` and `kassette-ctl version`.
- Common messages of the appliances (`auth.refus`, `auth.totp_requis`, `auth.totp_faux`, `auth.trop_essais`,
  `auth.session`, `enrol.*`, `compte.*`, `totp.*`, `console.*`): French and English text in `kassette/messages.py`
  (`MSG`), returned by the API with their key and translated by the interface from the key.
- Network: DNS search domains (`network.search`, System page, static address).
- About page: link to the public repository (https://github.com/gregoryrochevirt/kassette); `/api/about` returns
  `repository_url`.

### Changed
- Console banner in French and English: version, address, certificate fingerprint, administrator account, enrolment
  code while no account exists, recovery procedure; rewritten on every boot, after the account is created from the
  interface and after `reset-admin`.
- Enrolment code (formerly setup code): `XXXX-XXXX-XXXX-XXXX` (16 upper-case hexadecimal digits).
- `kassette-ctl reset-admin` also closes the open sessions, writes a new enrolment code and the audit entry
  `admin.reset` (actor `console`).
- Administrator user name: `^[a-z][a-z0-9_-]{2,31}$` (3 to 32 characters, no dot), the same in the OVF, the API and
  the interface.
- Throttling: 5 failed attempts in 5 minutes per address (was 8).
- First boot creates the certificate after reading the configuration file / OVF properties (host name included).
- Documentation: the recovery procedure no longer goes through the GRUB rescue mode.
- API under `/api/v1/…` (former `/api/…` paths kept as aliases); errors `{detail, key}`; sensitive actions of a
  Keycloak session require a sign-in less than 15 minutes old (key `auth.reauth`).
- The top tabs are replaced by the sidebar; the administrator account card of the System page moves to My account.

### Fixed
- `kassette-ctl seal` now leaves no trace of the build network in the OVA: journald switches to volatile storage
  until power-off, the on-disk journal, the Debian installer logs (`/var/log/installer`), the VMware Tools logs and
  the login records are removed, as is the installer cache `/var/cache/kassette-install` (it held the SSH key of
  the build machine), as are the rsyslog text logs (`/var/log/syslog`, `auth.log`…, rsyslog stopped first); the dhcpcd identity (DUID and stable-address secret) is removed so each appliance
  gets its own; the free space of `/` and `/boot` is overwritten with zeros, so deleted logs and leases cannot be
  read back from the exported disk; the network is brought down, dhcpcd stopped and `/etc/resolv.conf` emptied before that (ext4 reserved clusters
  are released while zeroing), so the build
  network's lease and DNS server are not written back at power-off (the seal cuts the network: run it from the
  console or through `systemd-run`).
- Build: `tools/ova-zerofree.py` zeroes, offline and without root, the free blocks of `/boot` and of the root LV
  (reserved blocks included) and the swap of the exported OVA, checks both file systems with `e2fsck -fn` and
  rebuilds the streamOptimized disk, OVF and manifest.

## [0.1.0] - 2026-12-25

First version (MVP).

### Added
- Debian 13 appliance: ISO built from the official netinst image (preseed), OVA exported from vSphere; second
  virtual disk formatted on first boot for the cartridges.
- Root engine `kassette-agent` (Unix socket, peer credentials, fixed list of operations) driving mhVTL 1.8.0 with its
  TCMU backend and `mhvtl-fabrics` for the iSCSI export.
- Web interface and API `kassette-api` over HTTPS: local administrator with TOTP and console setup code, English and
  French (browser language, remembered selector, API errors translated), theme selector Auto / Light / Dark
  (remembered, follows the system live, no flash on load) on every page and on the standalone diagram page.
- `tools/i18n-check.py`: translation check (keys in both languages, no hard-coded text, diagrams, API messages),
  run by the unit tests; `tools/ui.py theme-check` checks theme and language in a real browser.
- Libraries: IBM 03584L32 or generic changer, IBM ULT3580 LTO-5 to LTO-10 drives, slots, import/export station,
  compression; cartridges in batches with LTO barcodes (data, WORM, cleaning); iSCSI initiators with CHAP.
- Live robot view with animated moves, import/export from the interface, command log (decoded SCSI commands, own
  inventory reads hidden on request).
- **Ports** page (interface) with `docs/ports.md` and the standalone `docs/kassette-ports.html`, generated from a
  single source `kassette/ports.py` (served at `/api/ports`): every network flow (port, TCP/UDP, direction, service,
  required, encrypted, where to change it), three deployment diagrams (same network, dedicated iSCSI network,
  firewall between zones; TCP solid / UDP dashed, legend), ready-to-copy firewall rules (appliance nftables, zones
  nftables, Windows). A unit test checks the flows against the shipped firewall.
- **About** page, reachable without signing in: package and OVA versions (`/etc/kassette/appliance.json`, written
  when sealing), authors, AGPL-3.0-or-later license served at `/LICENSE`, complete source of the running version at
  `/source/kassette-<version>.tar.gz` (AGPL section 13), mhVTL source location, motto.
- `tools/docs/check-schemas.py`: renders every diagram in English / French, light / dark, and checks that each text
  stays inside its box and each arrow touches a box at both ends.
- Robot view legend built from the library's real barcodes; progress bar while the library units start. On first
  boot the library units are queued without waiting (`systemctl start --no-block`), so they start before the iSCSI
  export instead of after its 60-second timeout.
- Diagrams list kastel as a planned compatible backup application (tested: Veeam B&R 13, Bareos).
- Single configuration file `kassette-config` v1 (YAML / JSON), JSON Schema, export / preview / apply per section,
  read on first boot, secrets encrypted with a passphrase (scrypt + AES-256-GCM).
- Generated SVG diagrams (architecture, library and iSCSI export), standalone HTML page, live diagrams in the UI.
- Hash-chained audit log, nftables firewall (22, 443, 3260).
- Tested end to end against an appliance deployed from the OVA: Bareos 26 (backup, restore, import / export) and
  Veeam Backup & Replication 13 Community Edition on Windows Server 2025 (built-in Windows drivers, file to tape,
  restore, SHA-256 compared).
- Unit tests (model, mhVTL generators, configuration file round trip, TOTP, mtx parsing).
- Creating a library starts only its own daemons and iSCSI target; other libraries keep their sessions.
- First boot: SSH host keys generated per appliance, console address refreshed on every DHCP lease, configuration
  file result (source, applied, error) shown in the interface; `kassette-libraries.service` starts the libraries
  written by the first-boot file (unknown to the mhVTL systemd generator, which runs earlier) and applies the iSCSI
  export; a static address no longer leaves the previous DHCP lease on the interface.
- mhVTL corresponding source shipped in the appliance; licensing notes (`docs/licences.md`).
