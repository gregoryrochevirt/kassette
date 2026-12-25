# Changelog

All notable changes to kassette are listed here. Format: [Keep a Changelog](https://keepachangelog.com/), versions:
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- About page: link to the public repository (https://github.com/gregoryrochevirt/kassette); `/api/about` returns
  `repository_url`.

### Fixed
- `kassette-ctl seal` now leaves no trace of the build network in the OVA: journald switches to volatile storage
  until power-off, the on-disk journal, the Debian installer logs (`/var/log/installer`), the VMware Tools logs and
  the login records are removed, as is the installer cache `/var/cache/kassette-install` (it held the SSH key of
  the build machine); the dhcpcd identity (DUID and stable-address secret) is removed so each appliance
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
