# kassette

Virtual LTO tape library appliance. kassette emulates tape libraries (IBM TS3500 changer or a generic SMC changer)
with IBM ULT3580 LTO-5 to LTO-10 drives and barcoded cartridges, exports each library as an iSCSI target with
per-initiator CHAP, and is administered from an HTTPS web interface. Backup software (Veeam Backup & Replication,
Bareos, Bacula, Commvault and any software that drives a SCSI library) sees a real tape library.

It is meant for testing, training and lab use. A virtual tape library is disk storage: it is **not** an offline
(air-gapped) copy.

## Screenshots

Taken from a demo instance with sample data (light and dark themes, English and French interface).

| | |
|---|---|
| ![Dashboard](docs/screenshots/dashboard-dark-en.png) | ![Robot view](docs/screenshots/robot-light-en.png) |
| **Dashboard**: appliance, cartridge storage, iSCSI portals and open sessions, with a live diagram of the installation. | **Robot view**: drives with their loaded cartridges, storage slots, import/export door, identity and iSCSI export of a library. |
| ![Robot view, French](docs/screenshots/robot-dark-fr.png) | ![Libraries](docs/screenshots/libraries-light-fr.png) |
| **Robot view** (French UI, dark theme). | **Libraries** (French UI): emulated changer model, drives, slots, iSCSI target and connected initiators. |
| ![Command log](docs/screenshots/scsi-journal-dark-en.png) | ![System](docs/screenshots/system-light-en.png) |
| **Command log**: SCSI commands received by the changers and drives, and robot movements. | **System**: host name, time, network and iSCSI settings, power. |
| ![Ports](docs/screenshots/ports-dark-en.png) | ![About](docs/screenshots/about-light-fr.png) |
| **Ports**: every network flow of the appliance, for the firewalls. | **About** (French UI): version, authors, licence, source code and engine. |

## Features (version 0.1)

- Debian 13 appliance delivered as an OVA (VMware vSphere); a second virtual disk, if present, is formatted on first
  boot and holds the cartridges.
- Web interface over HTTPS, English and French (browser language first, then the remembered choice; API error
  messages follow the chosen language); theme Auto (follows the system setting live), Light or Dark, remembered,
  applied before the first paint; local administrator with mandatory TOTP; console setup code for the first sign-in.
- Libraries: IBM 03584L32 (TS3500) or generic changer profile, 1 to 8 drives, 4 to 500 slots, 1 to 16
  import/export slots, LTO-5 to LTO-10, compression (zstd, lz4, lzo, zlib or off).
- Cartridges created in batches from a barcode prefix (data, WORM, cleaning), with the LTO suffix of the generation
  (`L5` to `LA`, `LV` to `LH` for WORM, `CLNxxxCU` for cleaning).
- Import/export station: the operator inserts or removes cartridges from the interface while the library stays
  online; the backup software imports and exports them.
- Robot view (drives, robotic arm, slots, I/E station) refreshed live, with animated moves.
- Command log: SCSI commands received by the changer and drives (decoded by mhVTL), moves and service messages.
- Live architecture and library diagrams with real values.
- Single configuration file (YAML or JSON, `format: kassette-config`, JSON Schema in
  [`docs/kassette-config.schema.json`](docs/kassette-config.schema.json)): export, preview of the differences, apply
  per section; read on first boot (OVF property / guestinfo); secrets left out or encrypted with a passphrase
  (scrypt + AES-256-GCM).
- Tamper-evident audit log (SHA-256 hash chain, also sent to syslog).

## Architecture

```
browser ──HTTPS 443──▶ kassette-api (FastAPI, unprivileged "kassette" user, TOTP)
                          │ Unix socket, peer credentials checked, fixed list of operations
                          ▼
                       kassette-agent (root) ──▶ mhVTL files: device.conf, library_contents.*, fabrics.conf
                                               ──▶ mktape, vtlcmd, mhvtl-fabrics, systemd
backup server ──iSCSI 3260 (CHAP)──▶ LIO target ──▶ TCMU ──▶ mhvtl_tcmu_handler ──▶ vtllibrary / vtltape
```

The SCSI emulation is [mhVTL](https://github.com/markh794/mhvtl) 1.8.0 with its TCMU backend (no out-of-tree kernel
module: only the LIO modules of the Debian kernel). Diagrams: [`docs/kassette-schemas.html`](docs/kassette-schemas.html).

## Tested clients

| Client | Result |
|---|---|
| Debian 13, open-iscsi, `mtx`, `mt`, `sg3_utils` | library and drives detected (`lsscsi`, `mtx status`), load / unload, LTO-9 density |
| Bareos 26 (Debian 13) | `label barcodes`, full backup to tape, restore, files compared by SHA-256, import / export through the station (cartridge inserted and removed from the web interface) |
| Veeam Backup & Replication 13 Community Edition (Windows Server 2025) | library and drive detected with the Windows built-in drivers (`mchgr.inf`, `tape.inf`), backup server as tape server, inventory, media pool, file to tape job (full and incremental), restore to another folder, files compared by SHA-256 |

Both clients were tested against an appliance deployed from the OVA and configured by its first-boot configuration
file and the web interface only (no command line on the appliance).

Details and the exact steps: [`docs/guide.md`](docs/guide.md) (French).

## Build

```
packaging/build-deb.sh                      # build/deb/kassette_<version>_all.deb
iso/build-iso.sh --profile kassette --out build/kassette.iso \
  --deb build/deb/kassette_*.deb --deb build/deb/mhvtl_1.8.0_amd64.deb --deb build/deb/mhvtl-tcmu_1.8.0_amd64.deb
```

mhVTL packages are built from the upstream source with `dpkg-buildpackage`; the source archive used is shipped in
the appliance (`/usr/share/kassette/sources/`). The OVA is produced by installing the ISO in a VM, sealing it
(`kassette-ctl seal --poweroff`) and exporting it from the hypervisor as an OVA.

Tests: `python3 -m pytest tests/unit` (includes `tools/i18n-check.py`, the English / French translation check).

## Network ports

Every flow of the appliance (port, TCP/UDP, direction, encryption, where to change it), the deployment diagrams and
ready-to-copy firewall rules are on the **Ports** page of the web interface and in [`docs/ports.md`](docs/ports.md)
(French) / [`docs/kassette-ports.html`](docs/kassette-ports.html) (standalone, English and French). Inbound:
443/TCP (web interface), 3260/TCP (iSCSI), 22/TCP (SSH, optional). Outbound: DNS 53, NTP 123/UDP, DHCP.

## Authors

Gregory Roche and Claude Code.

> *Artificial intelligence is amazing — don't trust it.*
> kassette was written with the help of an AI: for all its talents, it sometimes gets things wrong, exactly like
> humans do. Check your backups 😊

## License

kassette is licensed under the GNU Affero General Public License v3.0 or later ([`LICENSE`](LICENSE)). The
appliance serves the license text at `/LICENSE` and the complete source code of the running version at
`/source/kassette-<version>.tar.gz`, both linked from the **About** page (AGPL-3.0 section 13).
mhVTL is licensed under the GPL-2.0 and is shipped as separate programs, driven through files and command lines;
kassette does not link any mhVTL code. Its corresponding source is in `/usr/share/kassette/sources/`. See
[`docs/licences.md`](docs/licences.md) (French).
