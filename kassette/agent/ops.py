"""Opérations du moteur root de kassette (liste fermée)."""
from __future__ import annotations

import collections
import glob
import json
import os
import re
import shutil
import subprocess
import time

from .. import mhvtl
from ..model import BARCODE_RE, Config, Library

ETC = os.environ.get('KASSETTE_MHVTL_ETC', '/etc/mhvtl')
HOME = os.environ.get('KASSETTE_CARTRIDGES', mhvtl.HOME)
STATE = os.environ.get('KASSETTE_AGENT_STATE', '/var/lib/kassette-agent')


class OpError(Exception):
    pass


def run(args: list[str], timeout: int = 120, check: bool = True, input: str | None = None) -> str:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, input=input)
    except FileNotFoundError:
        raise OpError(f'program not found: {args[0]}') from None
    except subprocess.TimeoutExpired:
        raise OpError(f'timeout: {args[0]}') from None
    if check and p.returncode != 0:
        msg = (p.stderr or p.stdout).strip().splitlines()
        raise OpError(f'{" ".join(args[:3])} : {msg[-1] if msg else "code " + str(p.returncode)}')
    return p.stdout


def _write(path: str, text: str, mode: int = 0o644) -> bool:
    """Écrit si le contenu change (fichier temporaire + rename). Renvoie True si modifié."""
    try:
        with open(path, encoding='utf-8') as f:
            if f.read() == text:
                os.chmod(path, mode)
                return False
    except FileNotFoundError:
        pass
    tmp = path + '.kassette-tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    return True


def _cfg(config: dict) -> Config:
    try:
        return Config.model_validate(config)
    except Exception as e:
        raise OpError(f'configuration refused: {e}') from None


def _check_bc(barcode: str) -> str:
    if not isinstance(barcode, str) or not re.fullmatch(BARCODE_RE, barcode):
        raise OpError('invalid barcode')
    return barcode


# ---------------------------------------------------------------- état

def _sg_for_serial() -> dict[str, dict]:
    """Périphériques SCSI locaux (tcm_loop) : numéro de série (VPD 0x80) → {sg, type, nst}."""
    res = {}
    for d in glob.glob('/sys/class/scsi_generic/sg*'):
        dev = os.path.join(d, 'device')
        try:
            typ = int(open(os.path.join(dev, 'type')).read().strip())
        except (OSError, ValueError):
            continue
        try:
            raw = open(os.path.join(dev, 'vpd_pg80'), 'rb').read()
            serial = raw[4:].decode('ascii', 'replace').split('\0')[0].strip()
        except OSError:
            # le noyau ne met pas la page 0x80 en cache pour un changeur (type 8) : la lire avec sg_vpd
            out = run(['sg_vpd', '-p', 'sn', '/dev/' + os.path.basename(d)], check=False)
            m = re.search(r'serial number:\s*(\S+)', out)
            if not m:
                continue
            serial = m.group(1)
        e = {'sg': '/dev/' + os.path.basename(d), 'type': typ}
        st = glob.glob(os.path.join(dev, 'scsi_tape', 'nst*'))
        if st:
            e['nst'] = '/dev/' + os.path.basename(sorted(st)[0])
        res[serial] = e
    return res


def _units() -> dict[str, str]:
    out = run(['systemctl', 'list-units', '--all', '--plain', '--no-legend', '--no-pager',
               'vtllibrary@*', 'vtltape@*', 'mhvtl*'], check=False)
    res = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 4:
            res[parts[0]] = parts[3]
    return res


def fabrics_status() -> dict:
    if not os.path.exists(os.path.join(ETC, 'fabrics.conf')):
        return {'targets': []}
    try:
        return json.loads(run(['mhvtl-fabrics', 'status'], timeout=30))
    except (OpError, json.JSONDecodeError) as e:
        return {'targets': [], 'error': str(e)}


# Inventaires lus par kassette lui-même (mtx status sur le bouclage local) : fenêtres (bibliothèque, début, fin)
# gardées pour masquer ces commandes dans le journal, et cache court pour ne pas interroger le changeur à chaque
# rafraîchissement de l'interface.
SELF_POLLS: collections.deque = collections.deque(maxlen=4000)
_INV_CACHE: dict[int, tuple[float, dict]] = {}
INV_TTL = 2.0


def library_status(lib_id: int, serial: str) -> dict:
    hit = _INV_CACHE.get(lib_id)
    if hit and time.monotonic() - hit[0] < INV_TTL and hit[1].get('serial') == serial:
        return hit[1]
    res = _library_status(lib_id, serial)
    res['serial'] = serial
    _INV_CACHE[lib_id] = (time.monotonic(), res)
    return res


def _library_status(lib_id: int, serial: str) -> dict:
    devs = _sg_for_serial()
    ch = devs.get(f'{serial}L0')
    res = {'id': lib_id, 'changer': ch, 'inventory': None, 'error': None}
    if not ch:
        res['error'] = 'changer not found on the local loopback (library stopped?)'
        return res
    t0 = time.time()
    try:
        res['inventory'] = mhvtl.parse_mtx_status(run(['mtx', '-f', ch['sg'], 'status'], timeout=30))
    except OpError as e:
        res['error'] = str(e)
    finally:
        SELF_POLLS.append((int(lib_id), t0, time.time()))
    res['drives'] = {}
    for n in range(1, 9):
        d = devs.get(f'{serial}D{n}')
        if d:
            res['drives'][n] = d
    return res


def status(libraries: list[dict] | None = None) -> dict:
    libs = []
    for l in libraries or []:
        libs.append(library_status(int(l['id']), str(l['serial'])))
    du = shutil.disk_usage(HOME if os.path.isdir(HOME) else '/')
    return {'units': _units(), 'fabrics': fabrics_status(), 'libraries': libs,
            'disk': {'path': HOME, 'total': du.total, 'used': du.used, 'free': du.free},
            'mhvtl_version': _mhvtl_version(), 'time': int(time.time())}


def _mhvtl_version() -> str | None:
    out = run(['dpkg-query', '-W', '-f', '${Version}', 'mhvtl'], check=False).strip()
    return out or None


def media_list(lib_id: int) -> list[dict]:
    d = os.path.join(HOME, str(int(lib_id)))
    res = []
    if not os.path.isdir(d):
        return res
    for bc in sorted(os.listdir(d)):
        p = os.path.join(d, bc)
        if not os.path.isdir(p) or not re.fullmatch(BARCODE_RE, bc):
            continue
        used = 0
        # mhVTL 1.8 : data.<partition>, indx.<partition>, meta.<partition>, mam, mhvtl_data
        for f in os.listdir(p):
            try:
                st = os.stat(os.path.join(p, f))
            except OSError:
                continue
            if os.path.isfile(os.path.join(p, f)):
                used += st.st_size
        res.append({'barcode': bc, 'disk_bytes': used})
    return res


# ---------------------------------------------------------------- application de la configuration

def _active_sessions(lib_ids: set[int]) -> list[str]:
    out = []
    for t in fabrics_status().get('targets', []):
        if t.get('id') in lib_ids:
            out += [i['name'] for i in t.get('initiators', []) if i.get('logged_in')]
    return out


def _ensure_media(lib: Library, barcodes: list[tuple[str, str]]):
    d = os.path.join(HOME, str(lib.id))
    os.makedirs(d, mode=0o755, exist_ok=True)
    for bc, kind in barcodes:
        if os.path.isdir(os.path.join(d, bc)):
            continue
        run(mhvtl.mktape_args(lib, bc, kind, ETC, HOME))


def configured_units(device_conf: str) -> list[str]:
    """Services mhVTL des bibliothèques et lecteurs décrits dans device.conf."""
    units = []
    for m in re.finditer(r'^(Library|Drive):\s*(\d+)', device_conf, re.M):
        units.append(('vtllibrary@' if m.group(1) == 'Library' else 'vtltape@') + m.group(2) + '.service')
    return units


def ensure_running() -> dict:
    """Au démarrage, après kassette-firstboot : démons de chaque bibliothèque configurée démarrés, puis export iSCSI
    appliqué s'il n'est pas actif. Les instances écrites par le premier démarrage ne sont pas connues du générateur
    de mhVTL, qui tourne avant lui ; ce passage les démarre. Sans effet si tout tourne déjà."""
    p = os.path.join(ETC, 'device.conf')
    units = configured_units(open(p).read()) if os.path.exists(p) else []
    rep = {'units': units, 'fabrics': 'unchanged'}
    if not units:
        return rep
    run(['systemctl', 'start'] + units, timeout=180)
    state = subprocess.run(['systemctl', 'is-active', 'mhvtl-fabrics.service'], capture_output=True, text=True).stdout.strip()
    if state != 'active':
        run(['systemctl', 'restart', 'mhvtl-fabrics.service'], timeout=180)
        rep['fabrics'] = 'restarted'
    return rep


def apply(config: dict, chap: dict, force: bool = False, start: bool = True) -> dict:
    """Écrit device.conf, library_contents.<id> et fabrics.conf ; crée les cartouches manquantes ; redémarre
    seulement ce qui doit l'être. Refuse un redémarrage de bibliothèque si un initiateur est connecté, sauf force.
    start=False (premier démarrage, depuis kassette-firstboot ordonné avant mhvtl.target) : fichiers écrits et
    cartouches créées sans démarrer les services, que systemd lance ensuite."""
    cfg = _cfg(config)
    if not isinstance(chap, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in chap.items()):
        raise OpError('chap: mapping of strings expected')
    dev_txt = mhvtl.device_conf(cfg, HOME)
    contents = {lib.id: mhvtl.library_contents(lib) for lib in cfg.libraries}
    fab_txt = mhvtl.fabrics_conf(cfg, chap)

    def same(path, txt):
        try:
            return open(path, encoding='utf-8').read() == txt
        except FileNotFoundError:
            return False

    restart = not same(os.path.join(ETC, 'device.conf'), dev_txt)
    changed_libs = {i for i, t in contents.items() if not same(os.path.join(ETC, f'library_contents.{i}'), t)}
    existing = {int(m.group(1)) for f in glob.glob(os.path.join(ETC, 'library_contents.*'))
                if (m := re.search(r'library_contents\.(\d+)$', f))}
    removed = existing - set(contents)
    # ajout pur : device.conf sans les nouvelles bibliothèques = fichier actuel, aucune autre bibliothèque modifiée
    # → seuls les démons des nouvelles bibliothèques démarrent, les sessions des autres continuent
    added = set(contents) - existing
    only_added = False
    if restart and added and not removed and changed_libs <= added:
        rest = cfg.model_copy(update={'libraries': [l for l in cfg.libraries if l.id not in added]})
        only_added = same(os.path.join(ETC, 'device.conf'), mhvtl.device_conf(rest, HOME)) if rest.libraries else False
    restart = (restart or bool(changed_libs) or bool(removed)) and not only_added
    if restart and not force:
        busy = _active_sessions(changed_libs | removed | ({l.id for l in cfg.libraries} if restart else set()))
        if busy:
            raise OpError('initiators connected (' + ', '.join(busy) + '): disconnect them or force')
    report = {'restart': restart, 'libraries_changed': sorted(changed_libs), 'removed': sorted(removed),
              'media_created': []}
    _write_mhvtl_conf()
    if restart and start:
        run(['systemctl', 'stop', 'mhvtl.target'], timeout=180)
        for i in removed:
            for suffix in ('', '.persist'):
                try:
                    os.unlink(os.path.join(ETC, f'library_contents.{i}{suffix}'))
                except FileNotFoundError:
                    pass
    for lib in cfg.libraries:
        before = {m['barcode'] for m in media_list(lib.id)}
        _ensure_media(lib, [(c.barcode, c.type) for c in lib.cartridges])
        report['media_created'] += sorted({c.barcode for c in lib.cartridges} - before)
    _write(os.path.join(ETC, 'device.conf'), dev_txt)
    for i, t in contents.items():
        if _write(os.path.join(ETC, f'library_contents.{i}'), t):
            try:   # le contenu voulu remplace l'état enregistré à l'arrêt
                os.unlink(os.path.join(ETC, f'library_contents.{i}.persist'))
            except FileNotFoundError:
                pass
    fab_changed = _write(os.path.join(ETC, 'fabrics.conf'), fab_txt, 0o600)
    run(['mhvtl-fabrics', 'check'], timeout=30)
    report['fabrics_changed'] = fab_changed
    report['added_online'] = sorted(added) if only_added else []
    if not start:
        # premier démarrage : les instances vtllibrary@ / vtltape@ écrites maintenant sont inconnues du générateur de
        # mhVTL (lancé plus tôt dans le démarrage). Elles sont mises en file sans attendre (--no-block : elles ne sont
        # pas ordonnées après kassette-firstboot, pas d'attente circulaire) ; ordonnées avant mhvtl.target, elles
        # démarrent avant mhvtl-fabrics (après mhvtl.target), qui trouve ainsi les périphériques TCMU prêts au lieu
        # d'attendre 60 s puis d'échouer.
        run(['systemctl', 'daemon-reload'])
        units = configured_units(dev_txt)
        if units:
            run(['systemctl', 'start', '--no-block'] + units)
        report['queued'] = units
    elif only_added:
        run(['systemctl', 'daemon-reload'])
        units = []
        for lib in cfg.libraries:
            if lib.id in added:
                units += [f'vtllibrary@{lib.id}.service'] + [f'vtltape@{lib.id + n}.service' for n in range(1, lib.drives + 1)]
        run(['systemctl', 'start'] + units, timeout=180)
        run(['systemctl', 'reload-or-restart', 'mhvtl-fabrics.service'], timeout=60)
    elif restart:
        run(['systemctl', 'daemon-reload'])
        if cfg.libraries:
            run(['systemctl', 'start', 'mhvtl.target'], timeout=180)
    elif fab_changed:
        run(['systemctl', 'reload-or-restart', 'mhvtl-fabrics.service'], timeout=60)
    return report


def _write_mhvtl_conf():
    txt = ('# kassette: generated file (mhvtl.conf(5))\n'
           f'MHVTL_HOME_PATH={HOME}\n'
           'CAPACITY=500\n'
           'VERBOSE=1\n'
           'VTL_DEBUG=0\n'
           'MHVTL_BACKEND=tcmu\n'
           'MHVTL_TCMU_LOOPBACK=yes\n')
    if _write(os.path.join(ETC, 'mhvtl.conf'), txt):
        run(['systemctl', 'daemon-reload'])


def library_contents_live(lib_id: int) -> dict:
    """État enregistré par vtllibrary (PERSIST) ou fichier voulu, pour resynchroniser la configuration."""
    for suffix in ('.persist', ''):
        p = os.path.join(ETC, f'library_contents.{int(lib_id)}{suffix}')
        if os.path.exists(p):
            return mhvtl.parse_library_contents(open(p, encoding='utf-8').read())
    return {'drives': {}, 'map': {}, 'slots': {}}


# ---------------------------------------------------------------- porte d'import / export et cartouches

def vtlcmd(lib_id: int, words: list[str]) -> str:
    return run(['vtlcmd', str(int(lib_id))] + words, timeout=30).strip()


def map_op(lib_id: int, action: str, barcode: str | None = None, library: dict | None = None,
           kind: str = 'data') -> str:
    if action == 'open':
        return vtlcmd(lib_id, ['open', 'map'])
    if action == 'close':
        return vtlcmd(lib_id, ['close', 'map'])
    if action == 'list':
        return vtlcmd(lib_id, ['list', 'map'])
    if action == 'empty':
        return vtlcmd(lib_id, ['empty', 'map'] + ([_check_bc(barcode)] if barcode else []))
    if action == 'load':
        bc = _check_bc(barcode)
        if library is None:
            raise OpError('library required to create the cartridge')
        lib = Library.model_validate(library)
        if kind not in ('data', 'worm', 'clean'):
            raise OpError('invalid cartridge type')
        _ensure_media(lib, [(bc, kind)])
        return vtlcmd(lib_id, ['load', 'map', bc])
    raise OpError(f'unknown action: {action}')


def media_delete(lib_id: int, barcode: str) -> bool:
    bc = _check_bc(barcode)
    p = os.path.join(HOME, str(int(lib_id)), bc)
    if not os.path.isdir(p):
        return False
    shutil.rmtree(p)
    return True


def library_purge(lib_id: int) -> bool:
    """Supprime les fichiers de cartouches d'une bibliothèque retirée de la configuration."""
    lib_id = int(lib_id)
    if not 10 <= lib_id <= 90:
        raise OpError('identifier out of bounds')
    for f in glob.glob(os.path.join(ETC, f'library_contents.{lib_id}*')):
        raise OpError(f'library still configured: {f}')
    p = os.path.join(HOME, str(lib_id))
    if os.path.isdir(p):
        shutil.rmtree(p)
        return True
    return False


# ---------------------------------------------------------------- journal

UNITS_JOURNAL = ('vtllibrary@*', 'vtltape@*', 'mhvtl-tcmu-handler', 'mhvtl-fabrics', 'kassette-agent')


def _own_poll(unit: str, ts_us: int) -> bool:
    m = re.fullmatch(r'vtllibrary@(\d+)\.service', unit)
    if not m:
        return False
    lib, ts = int(m.group(1)), ts_us / 1e6
    return any(l == lib and a - 0.05 <= ts <= b + 0.25 for l, a, b in SELF_POLLS)


def journal(lines: int = 300, since: str | None = None, hide_self: bool = True) -> list[dict]:
    lines = max(1, min(int(lines), 2000))
    args = ['journalctl', '-o', 'json', '--no-pager', '-n', str(lines * 5 if hide_self else lines)]
    for u in UNITS_JOURNAL:
        args += ['-u', u]
    if since:
        if not re.fullmatch(r'^[0-9]{10,16}$', str(since)):
            raise OpError('since: timestamp in microseconds expected')
        args += ['--since', '@' + str(int(since) // 1_000_000)]
    out = []
    for line in run(args, timeout=30, check=False).splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = e.get('MESSAGE')
        if isinstance(msg, list):
            msg = bytes(msg).decode('utf-8', 'replace')
        ts, unit = int(e.get('__REALTIME_TIMESTAMP', 0)), e.get('_SYSTEMD_UNIT', '')
        if hide_self and _own_poll(unit, ts):
            continue
        out.append({'ts': ts, 'unit': unit,
                    'ident': e.get('SYSLOG_IDENTIFIER', ''), 'prio': int(e.get('PRIORITY', 6)), 'msg': msg or ''})
    return out[-lines:]


# ---------------------------------------------------------------- système

def system_apply(system: dict, network: dict | None = None) -> dict:
    from .system import apply_system
    return apply_system(system, network)


def system_info() -> dict:
    from .system import info
    return info()


def power(action: str) -> str:
    if action not in ('reboot', 'poweroff'):
        raise OpError('action: reboot or poweroff')
    subprocess.Popen(['systemctl', '--no-block', action])
    return action


def issue_refresh() -> bool:
    """Bannière de la console réécrite (après la création du compte admin par l'interface : code d'enrôlement retiré)."""
    from .. import cli
    cli.issue()
    return True


def _appbackup(name):
    def f(**kw):
        from . import appbackup
        return getattr(appbackup, name)(**kw)
    f.__name__ = name
    return f


def _admin(name):
    def f(**kw):
        from . import admin
        return getattr(admin, name)(**kw)
    f.__name__ = name
    return f


OPS = {
    'issue_refresh': issue_refresh,
    **{n: _admin(n) for n in ('syslog_apply', 'syslog_test', 'ssh_keys_apply', 'ssh_keys_list', 'tls_import',
                              'tls_selfsigned', 'update_install')},
    **{n: _appbackup(n) for n in ('appbackup_export', 'appbackup_restore', 'appbackup_restart_api')},
    'status': status, 'apply': apply, 'media_list': media_list, 'library_contents_live': library_contents_live,
    'map': map_op, 'media_delete': media_delete, 'library_purge': library_purge, 'journal': journal,
    'system_apply': system_apply, 'system_info': system_info, 'power': power, 'fabrics_status': fabrics_status,
}
READ_ONLY = {'ssh_keys_list', 'status', 'media_list', 'library_contents_live', 'journal', 'system_info', 'fabrics_status'}
