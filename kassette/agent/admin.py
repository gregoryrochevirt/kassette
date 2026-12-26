"""Opérations d'administration du moteur root : envoi syslog (rsyslog), clés SSH du compte de maintenance,
certificat HTTPS, installation d'une mise à jour (paquet kassette). Arguments validés ici : l'API n'est pas root."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time

from ..model import Access, Syslog
from .ops import OpError, _write, run

RSYSLOG_CONF = '/etc/rsyslog.d/60-kassette-remote.conf'
RSYSLOG_CA = '/etc/kassette/syslog-ca.pem'
TLS = '/var/lib/kassette/tls'
UPDATES = '/var/lib/kassette/updates'
OPS_HOME = '/home/kassette-ops'


# ------------------------------------------------------------------ syslog distant
def syslog_conf(sl: Syslog) -> str:
    """Configuration rsyslog : tous les messages au-dessus de la sévérité choisie, format RFC 5424."""
    # entrée : imuxsock de la configuration Debian (journald transmet au socket syslog) ; pas d'imjournal, qui
    # doublerait chaque message et renverrait tout l'historique du journal au premier démarrage
    lines = ['# kassette : envoi au serveur syslog distant (Administration > Journaux). Fichier réécrit par kassette.']
    tls = sl.protocol == 'tls'
    if tls:
        lines.append(f'global(DefaultNetstreamDriver="gtls"'
                     + (f' DefaultNetstreamDriverCAFile="{RSYSLOG_CA}"' if sl.ca_pem else '') + ')')
    params = [f'target="{sl.host}"', f'port="{sl.port}"', f'protocol="{"udp" if sl.protocol == "udp" else "tcp"}"',
              'template="RSYSLOG_SyslogProtocol23Format"', 'action.resumeRetryCount="-1"',
              'queue.type="LinkedList"', 'queue.size="10000"']
    if sl.protocol != 'udp':
        params.append('TCP_Framing="octet-counted"')
    if tls:
        params += ['StreamDriver="gtls"', 'StreamDriverMode="1"',
                   f'StreamDriverAuthMode="{"x509/certvalid" if sl.ca_pem else "anon"}"']
    lines.append(f'*.{sl.severity} action(type="omfwd" ' + ' '.join(params) + ')')
    return '\n'.join(l for l in lines if l) + '\n'


def syslog_apply(syslog: dict) -> dict:
    sl = Syslog.model_validate(syslog)
    if not sl.enabled or not sl.host:
        if os.path.exists(RSYSLOG_CONF):
            os.unlink(RSYSLOG_CONF)
            run(['systemctl', 'restart', 'rsyslog.service'], check=False)
        return {'enabled': False}
    if not shutil.which('rsyslogd'):
        raise OpError('rsyslog is not installed')
    if sl.ca_pem:
        os.makedirs('/etc/kassette', exist_ok=True)
        _write(RSYSLOG_CA, sl.ca_pem.strip() + '\n', 0o644)
    _write(RSYSLOG_CONF, syslog_conf(sl), 0o644)
    run(['rsyslogd', '-N1'], timeout=30)
    run(['systemctl', 'enable', '--now', 'rsyslog.service'], timeout=60)
    run(['systemctl', 'restart', 'rsyslog.service'], timeout=60)
    return {'enabled': True, 'target': f'{sl.host}:{sl.port}/{sl.protocol}'}


def syslog_test(actor: str) -> dict:
    if not os.path.exists(RSYSLOG_CONF):
        raise OpError('no remote syslog server configured')
    if not re.fullmatch(r'^[A-Za-z0-9@._:-]{1,100}$', actor or ''):
        actor = '?'
    text = f'kassette {os.uname().nodename}: syslog test message requested by {actor}'
    run(['logger', '-t', 'kassette-test', '-p', 'user.notice', text])
    return {'message': text}


# ------------------------------------------------------------------ clés SSH du compte de maintenance
def ssh_keys_apply(access: dict) -> dict:
    keys = Access.model_validate(access).ssh_keys
    d = f'{OPS_HOME}/.ssh'
    if not os.path.isdir(OPS_HOME):
        raise OpError('maintenance account not found')
    os.makedirs(d, mode=0o700, exist_ok=True)
    shutil.chown(d, 'kassette-ops', 'kassette-ops')
    p = f'{d}/authorized_keys'
    if keys:
        _write(p, '\n'.join(keys) + '\n', 0o600)
        shutil.chown(p, 'kassette-ops', 'kassette-ops')
    elif os.path.exists(p):
        os.unlink(p)
    return {'keys': len(keys)}


def ssh_keys_list() -> list[dict]:
    """Clés autorisées réelles : type, empreinte SHA-256, commentaire (ssh-keygen -lf)."""
    p = f'{OPS_HOME}/.ssh/authorized_keys'
    if not os.path.exists(p):
        return []
    out = []
    for l in open(p).read().splitlines():
        l = l.strip()
        if not l or l.startswith('#'):
            continue
        r = subprocess.run(['ssh-keygen', '-lf', '-'], input=l, capture_output=True, text=True)
        f = r.stdout.split()
        if r.returncode == 0 and len(f) >= 2:
            out.append({'bits': f[0], 'fingerprint': f[1], 'comment': ' '.join(f[2:-1]),
                        'type': f[-1].strip('()'), 'key': l})
    return out


# ------------------------------------------------------------------ certificat HTTPS
def _restart_api():
    # différé : la réponse HTTP part avant le redémarrage de l'interface
    run(['systemd-run', '--on-active=2', '--timer-property=AccuracySec=100ms', 'systemctl', 'restart',
         'kassette-api.service'], check=False)


def tls_import(cert_pem: str, key_pem: str) -> dict:
    if len(cert_pem) > 100_000 or len(key_pem) > 20_000 or '-----BEGIN' not in cert_pem or 'PRIVATE KEY-----' not in key_pem:
        raise OpError('PEM certificate and private key expected')
    with tempfile.TemporaryDirectory() as tmp:
        c, k = f'{tmp}/c.pem', f'{tmp}/k.pem'
        open(c, 'w').write(cert_pem.strip() + '\n')
        fd = os.open(k, os.O_WRONLY | os.O_CREAT, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(key_pem.strip() + '\n')
        run(['openssl', 'x509', '-in', c, '-noout'])
        a = run(['openssl', 'x509', '-in', c, '-noout', '-pubkey'])
        b = run(['openssl', 'pkey', '-in', k, '-pubout'])
        if a.strip() != b.strip():
            raise OpError('the private key does not match the certificate')
        for src, dst, mode in ((c, f'{TLS}/cert.pem', 0o640), (k, f'{TLS}/key.pem', 0o600)):
            shutil.copyfile(src, dst + '.new')
            os.chmod(dst + '.new', mode)
            shutil.chown(dst + '.new', 'kassette', 'kassette')
            os.replace(dst + '.new', dst)
    _restart_api()
    return {'imported': True}


def tls_selfsigned() -> dict:
    from .. import cli
    for f in ('cert.pem', 'key.pem'):
        try:
            os.unlink(f'{TLS}/{f}')
        except FileNotFoundError:
            pass
    cli.ensure_tls()
    cli.issue()
    _restart_api()
    return {'regenerated': True}


# ------------------------------------------------------------------ mise à jour
def update_install(name: str) -> dict:
    """Installe un paquet kassette déposé par l'API dans /var/lib/kassette/updates (nom contrôlé, paquet vérifié).
    Lancé dans une unité systemd transitoire : le postinst redémarre kassette-agent et kassette-api, l'installation
    ne doit pas appartenir à leur groupe de processus. Journal : /var/lib/kassette/updates/install.log."""
    if not re.fullmatch(r'^kassette_[0-9][0-9A-Za-z.+~-]{0,40}_all\.deb$', name or ''):
        raise OpError('invalid package name')
    p = os.path.join(UPDATES, name)
    if not os.path.isfile(p):
        raise OpError('package not found')
    if run(['dpkg-deb', '-f', p, 'Package']).strip() != 'kassette':
        raise OpError('not a kassette package')
    ver = run(['dpkg-deb', '-f', p, 'Version']).strip()
    if not re.fullmatch(r'[0-9][0-9A-Za-z.+~-]{0,40}', ver):     # repris dans la ligne de commande du shell
        raise OpError('invalid package version')
    log = os.path.join(UPDATES, 'install.log')
    # apt-get résout les dépendances (dépôt Debian joignable) ; sinon dpkg seul, sans téléchargement
    # aucune question possible (pas de terminal) : fichiers de configuration modifiés sur place gardés
    # (--force-confdef --force-confold), sinon dpkg s'arrête sur la question et laisse le paquet à moitié configuré
    keep = '--force-confdef --force-confold'
    script = (f'echo "== $(date -Is) kassette {ver}"; '
              f'apt-get install -y --no-install-recommends -o Dpkg::Options::=--force-confdef '
              f'-o Dpkg::Options::=--force-confold {p} || dpkg {keep} -i {p}; echo "== code $?"')
    run(['systemd-run', '--unit', f'kassette-update-{int(time.time())}', '--collect',
         '--setenv=DEBIAN_FRONTEND=noninteractive', '-p', f'StandardOutput=append:{log}',
         '-p', f'StandardError=append:{log}', '/bin/sh', '-c', script])
    return {'installing': ver}
