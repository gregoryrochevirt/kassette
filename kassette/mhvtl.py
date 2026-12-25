"""Traduction de la configuration kassette vers les fichiers de mhVTL (fonctions pures, testées).

- device.conf(5) : une entrée « Library » par bibliothèque et une entrée « Drive » par lecteur ;
- library_contents.<id>(5) : lecteurs, bras, porte d'import / export, emplacements et codes-barres ;
- fabrics.conf(5) : une cible iSCSI par bibliothèque (changeur en LUN 0, lecteur n en LUN n), ACL par initiateur et
  CHAP par initiateur.
mhVTL lit ces fichiers ; kassette ne modifie jamais son code.
"""
from __future__ import annotations

import re

from .model import IBM_DRIVE, PROFILES, Config, Library

HOME = '/var/lib/kassette/cartridges'
LTO_DENSITY = {'LTO5': 'LTO5', 'LTO6': 'LTO6', 'LTO7': 'LTO7', 'LTO8': 'LTO8', 'LTO9': 'LTO9', 'LTO10': 'LTO10'}
COMPRESSION = {'zstd': 'zstd', 'lz4': 'lz4', 'lzo': 'lzo', 'zlib': 'zlib'}


def serial_prefix(machine_id: str, lib_id: int) -> str:
    """Préfixe stable des numéros de série : « KS » + 4 caractères de l'identifiant machine + n° de bibliothèque."""
    h = re.sub(r'[^0-9a-f]', '', machine_id.lower())[:4].upper() or '0000'
    return f'KS{h}{lib_id // 10}'


def drive_serial(lib: Library, n: int) -> str:
    return f'{lib.serial}D{n}'


def library_serial(lib: Library) -> str:
    return f'{lib.serial}L0'


def device_conf(cfg: Config, home: str = HOME) -> str:
    out = ['VERSION: 5', '']
    for k, lib in enumerate(sorted(cfg.libraries, key=lambda x: x.id)):
        p = PROFILES[lib.profile]
        base = k * 10
        out += [f'Library: {lib.id:02d} CHANNEL: 00 TARGET: {base:02d} LUN: 00',
                f' Vendor identification: {p["vendor"]}',
                f' Product identification: {p["product"]}',
                f' Product revision level: {p["revision"]}',
                f' Unit serial number: {library_serial(lib)}',
                f' NAA: {lib.id:02d}:22:33:44:ab:00:{base:02x}:00',
                f' Home directory: {home}/{lib.id}',
                ' PERSIST: True',
                ' Backoff: 400',
                f' fifo: /run/mhvtl/fifo-{lib.id}',
                '']
        for n in range(1, lib.drives + 1):
            did = lib.id + n
            out += [f'Drive: {did:02d} CHANNEL: 00 TARGET: {base + n:02d} LUN: 00',
                    f' Library ID: {lib.id:02d} Slot: {n:02d}',
                    ' Vendor identification: IBM',
                    f' Product identification: {IBM_DRIVE[lib.generation]}',
                    ' Product revision level: 2160',
                    f' Unit serial number: {drive_serial(lib, n)}',
                    f' NAA: {lib.id:02d}:22:33:44:ab:{n:02x}:{base + n:02x}:00']
            if lib.compression == 'off':
                out.append(' Compression: factor 1 enabled 0')
            else:
                out += [' Compression: factor 1 enabled 1', f' Compression type: {COMPRESSION[lib.compression]}']
            out += [' Backoff: 400', '']
    return '\n'.join(out) + '\n'


def library_contents(lib: Library, slot_map: dict[int, str] | None = None) -> str:
    """slot_map : emplacement → code-barres (état courant) ; par défaut, les cartouches de la configuration."""
    if slot_map is None:
        slot_map = {c.slot: c.barcode for c in lib.cartridges if c.slot is not None}
    out = [f'# kassette — bibliothèque {lib.name} ({lib.id}), fichier généré', '', 'VERSION: 2', '']
    out += [f'Drive {n}:' for n in range(1, lib.drives + 1)]
    out += ['', 'Picker 1:', '']
    out += [f'MAP {n}:' for n in range(1, lib.map_slots + 1)]
    out.append('')
    for s in range(1, lib.slots + 1):
        bc = slot_map.get(s)
        out.append(f'Slot {s}: {bc}' if bc else f'Slot {s}:')
    return '\n'.join(out) + '\n'


def parse_library_contents(text: str) -> dict:
    """Lit library_contents(.persist) : {'drives': {n: bc}, 'map': {n: bc}, 'slots': {n: bc}}."""
    res = {'drives': {}, 'map': {}, 'slots': {}}
    for line in text.splitlines():
        m = re.match(r'^(Drive|MAP|Slot)\s+(\d+):\s*(\S*)', line)
        if not m:
            continue
        key = {'Drive': 'drives', 'MAP': 'map', 'Slot': 'slots'}[m.group(1)]
        if m.group(3):
            res[key][int(m.group(2))] = m.group(3)
    return res


def fabrics_conf(cfg: Config, chap: dict[str, str]) -> str:
    """chap : « <id>/<iqn> » → secret. Un initiateur avec chap_user mais sans secret est refusé en amont."""
    out = ['# kassette — export iSCSI (fichier généré, mode 0600)', 'VERSION: 1', '', 'iSCSI:']
    for p in cfg.iscsi.portals:
        out.append(f' Portal: {p}')
    for n in cfg.iscsi.allowed_networks:
        out.append(f' Allowed network: {n}')
    out.append(f' Base name: {base_name(cfg)}')
    out.append('')
    for lib in sorted(cfg.libraries, key=lambda x: x.id):
        if not lib.initiators and not lib.demo_mode:
            continue
        out.append(f'iSCSI target: {lib.id}')
        out.append(f' Target name: {target_name(cfg, lib)}')
        for i in lib.initiators:
            out.append(f' Initiator name: {i.iqn}')
            if i.chap_user:
                sec = chap.get(f'{lib.id}/{i.iqn}')
                if not sec:
                    raise ValueError(f'missing CHAP secret for {i.iqn} ({lib.name})')
                out.append(f'  Initiator CHAP name: {i.chap_user}')
                out.append(f'  Initiator CHAP secret: {sec}')
        if lib.demo_mode:
            out.append(' Demo mode: yes')
        out.append('')
    return '\n'.join(out) + '\n'


def base_name(cfg: Config) -> str:
    return cfg.iscsi.base_name or f'iqn.2003-01.org.linux-iscsi.{cfg.system.hostname}:kassette'


def target_name(cfg: Config, lib: Library) -> str:
    return f'{base_name(cfg)}.{lib.name}'


def mktape_args(lib: Library, barcode: str, kind: str, config_dir: str = '/etc/mhvtl',
                home: str = HOME) -> list[str]:
    t = {'data': 'data', 'worm': 'WORM', 'clean': 'clean'}[kind]
    return ['mktape', '-l', str(lib.id), '-m', barcode, '-s', str(lib.capacity_mb), '-t', t,
            '-d', LTO_DENSITY[lib.generation], '-C', config_dir, '-H', f'{home}/{lib.id}']


def parse_mtx_status(text: str) -> dict:
    """Sortie de « mtx status » → lecteurs, emplacements, porte d'import / export (avec code-barres)."""
    res = {'drives': [], 'slots': [], 'map': []}
    for line in text.splitlines():
        line = line.strip()
        m = re.match(r'^Data Transfer Element (\d+):(Empty|Full)(?: \(Storage Element (\d+) Loaded\))?'
                     r'(?::VolumeTag\s*=\s*(\S+))?', line)
        if m:
            res['drives'].append({'index': int(m.group(1)), 'full': m.group(2) == 'Full',
                                  'from_slot': int(m.group(3)) if m.group(3) else None, 'barcode': m.group(4)})
            continue
        m = re.match(r'^Storage Element (\d+)( IMPORT/EXPORT)?:(Empty|Full)(?:\s*:VolumeTag=(\S+))?', line)
        if m:
            e = {'element': int(m.group(1)), 'full': m.group(3) == 'Full', 'barcode': m.group(4)}
            (res['map'] if m.group(2) else res['slots']).append(e)
    return res
