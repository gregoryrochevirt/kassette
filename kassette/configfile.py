"""Fichier de configuration unique (format « kassette-config », version 1) : lecture, export, différences.

Un seul fichier YAML ou JSON décrit toute l'appliance : système, réseau, compte admin, export iSCSI, bibliothèques,
lecteurs, cartouches et codes-barres, initiateurs et CHAP. Les secrets (TOTP de l'admin, secrets CHAP) sont absents
ou chiffrés par une phrase de passe (crypto.encrypt_secrets). Le même modèle valide l'état de l'appliance : un
fichier accepté ici l'est aussi à l'application.
"""
from __future__ import annotations

import datetime
import json

import yaml

from . import __version__, crypto
from .model import Config, Secrets

SECTIONS = ('system', 'network', 'admin', 'iscsi', 'access', 'alerts', 'syslog', 'updates', 'libraries')
MAX_BYTES = 4 << 20


class ConfigFileError(ValueError):
    pass


def parse(text: str | bytes, passphrase: str | None = None) -> tuple[Config, Secrets]:
    if isinstance(text, bytes):
        if len(text) > MAX_BYTES:
            raise ConfigFileError('file too large (4 MiB max)')
        text = text.decode('utf-8')
    if len(text) > MAX_BYTES:
        raise ConfigFileError('file too large (4 MiB max)')
    try:
        data = json.loads(text) if text.lstrip().startswith('{') else yaml.safe_load(text)
    except (yaml.YAMLError, json.JSONDecodeError) as e:
        raise ConfigFileError(f'unreadable file: {e}') from None
    if not isinstance(data, dict):
        raise ConfigFileError('a mapping is expected at the top level')
    if data.get('format') != 'kassette-config':
        raise ConfigFileError('format: kassette-config expected')
    try:
        cfg = Config.model_validate(data)
    except Exception as e:
        raise ConfigFileError(f'invalid configuration: {e}') from None
    try:
        sec = crypto.decrypt_secrets(cfg.secrets, passphrase)
    except ValueError as e:
        raise ConfigFileError(str(e)) from None
    for lib in cfg.libraries:
        for i in lib.initiators:
            if i.chap_user and f'{lib.id}/{i.iqn}' not in sec.chap:
                # secret absent : il sera généré à l'application (affiché une fois dans l'interface)
                pass
    return cfg, sec


def export(cfg: Config, sec: Secrets, passphrase: str | None, hostname: str, fmt: str = 'yaml',
           comment: str = '') -> str:
    out = cfg.model_copy(deep=True)
    out.meta.exported_at = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()
    out.meta.exported_from = hostname
    out.meta.kassette_version = __version__
    if comment:
        out.meta.comment = comment
    out.secrets = crypto.encrypt_secrets(sec, passphrase) if passphrase else None
    d = out.model_dump(mode='json', exclude_none=True)
    head = ('# kassette configuration file (format kassette-config, version 1)\n'
            '# Schema: docs/kassette-config.schema.json\n')
    if fmt == 'json':
        return json.dumps(d, indent=2, ensure_ascii=False) + '\n'
    return head + yaml.safe_dump(d, sort_keys=False, allow_unicode=True, default_flow_style=False)


def diff(current: Config, new: Config) -> dict:
    """Différences par section : {section: {'changed': bool, 'before': ..., 'after': ...}}, plus le détail par
    bibliothèque (ajoutée, supprimée, modifiée) et les cartouches ajoutées / retirées."""
    res = {}
    cur = current.model_dump(mode='json', exclude_none=True)
    nxt = new.model_dump(mode='json', exclude_none=True)
    for s in SECTIONS:
        if s == 'admin':
            a = {k: v for k, v in cur.get(s, {}).items() if k != 'password_hash'}
            b = {k: v for k, v in nxt.get(s, {}).items() if k != 'password_hash'}
            b_pw = 'password_hash' in nxt.get(s, {})
            res[s] = {'changed': a != b or b_pw, 'before': a, 'after': dict(b, password_hash='(set)' if b_pw else None)}
            continue
        res[s] = {'changed': cur.get(s) != nxt.get(s), 'before': cur.get(s), 'after': nxt.get(s)}
    libs = []
    cl = {l.id: l for l in current.libraries}
    nl = {l.id: l for l in new.libraries}
    for i in sorted(set(cl) | set(nl)):
        a, b = cl.get(i), nl.get(i)
        if a and not b:
            libs.append({'id': i, 'name': a.name, 'change': 'removed'})
        elif b and not a:
            libs.append({'id': i, 'name': b.name, 'change': 'added', 'cartridges': len(b.cartridges)})
        elif a.model_dump() != b.model_dump():
            ab = {c.barcode for c in a.cartridges}
            bb = {c.barcode for c in b.cartridges}
            shape = [k for k in ('profile', 'generation', 'drives', 'slots', 'map_slots', 'capacity_mb',
                                 'compression') if getattr(a, k) != getattr(b, k)]
            libs.append({'id': i, 'name': b.name, 'change': 'modified', 'shape': shape,
                         'cartridges_added': sorted(bb - ab), 'cartridges_removed': sorted(ab - bb),
                         'initiators_changed': [x.model_dump() for x in a.initiators] !=
                                               [x.model_dump() for x in b.initiators]})
    res['libraries_detail'] = libs
    return res


def merge(current: Config, new: Config, sections: list[str]) -> Config:
    out = current.model_copy(deep=True)
    for s in sections:
        if s not in SECTIONS:
            raise ConfigFileError(f'unknown section: {s}')
        if s == 'admin' and not new.admin.password_hash:
            out.admin.username = new.admin.username
            continue
        setattr(out, s, getattr(new, s).model_copy(deep=True) if s != 'libraries'
                else [l.model_copy(deep=True) for l in new.libraries])
    return Config.model_validate(out.model_dump())
