"""Réglages système appliqués par le moteur root : nom d'hôte, fuseau horaire, NTP, réseau de management.

Réseau : ifupdown (paquet de l'installateur Debian), fichier /etc/network/interfaces.d/kassette réécrit et carte
redémarrée. Appliqué au premier démarrage (fichier de configuration) ou depuis l'interface (page Système).
"""
from __future__ import annotations

import ipaddress
import os
import shutil
import socket

from ..model import Network, System
from .ops import OpError, _write, run


def _iface(name: str) -> str:
    if name != 'auto':
        if not os.path.exists(f'/sys/class/net/{name}'):
            raise OpError(f'network card not found: {name}')
        return name
    for l in open('/proc/net/route').read().splitlines()[1:]:
        f = l.split()
        if f[1] == '00000000':
            return f[0]
    cands = sorted(n for n in os.listdir('/sys/class/net') if n.startswith(('en', 'eth')))
    if not cands:
        raise OpError('no network card')
    return cands[0]


def interfaces_text(net: Network, iface: str) -> str:
    lines = ['# kassette: management network (generated)', f'allow-hotplug {iface}']
    if net.mode == 'dhcp':
        lines.append(f'iface {iface} inet dhcp')
    else:
        itf = ipaddress.ip_interface(net.address)
        lines += [f'iface {iface} inet static', f'    address {itf.with_prefixlen}']
        if net.gateway:
            lines.append(f'    gateway {net.gateway}')
        if net.dns:
            lines.append('    dns-nameservers ' + ' '.join(net.dns))
        if net.search:
            lines.append('    dns-search ' + ' '.join(net.search))
    return '\n'.join(lines) + '\n'


def apply_system(system: dict, network: dict | None = None) -> dict:
    s = System.model_validate(system)
    rep = {}
    if socket.gethostname() != s.hostname:
        run(['hostnamectl', 'set-hostname', s.hostname])
        hosts = open('/etc/hosts').read().splitlines()
        hosts = [l for l in hosts if not l.startswith('127.0.1.1')]
        hosts.insert(1, f'127.0.1.1\t{s.hostname}')
        _write('/etc/hosts', '\n'.join(hosts) + '\n')
        rep['hostname'] = s.hostname
    if os.path.exists(f'/usr/share/zoneinfo/{s.timezone}'):
        run(['timedatectl', 'set-timezone', s.timezone], check=False)
        rep['timezone'] = s.timezone
    if s.ntp and os.path.isdir('/etc/chrony/sources.d'):
        if _write('/etc/chrony/sources.d/kassette.sources', ''.join(f'server {n} iburst\n' for n in s.ntp)):
            run(['systemctl', 'reload-or-restart', 'chrony'], check=False)
        rep['ntp'] = s.ntp
    if network is not None:
        n = Network.model_validate(network)
        iface = _iface(n.interface)
        txt = interfaces_text(n, iface)
        base = open('/etc/network/interfaces').read() if os.path.exists('/etc/network/interfaces') else ''
        old = open('/etc/network/interfaces.d/kassette').read() \
            if os.path.exists('/etc/network/interfaces.d/kassette') else None
        if old != txt or 'kassette' not in base:
            # carte arrêtée avec son ANCIENNE description (sinon le client DHCP d'avant resterait actif et
            # rajouterait son bail à côté de l'adresse fixe)
            run(['ifdown', '--force', iface], check=False, timeout=60)
            if n.mode == 'static' and shutil.which('dhcpcd'):
                run(['dhcpcd', '--exit', iface], check=False, timeout=30)
            # l'installateur décrit la carte dans /etc/network/interfaces : on ne garde que lo et l'inclusion
            _write('/etc/network/interfaces', 'source /etc/network/interfaces.d/*\n\nauto lo\niface lo inet loopback\n')
            os.makedirs('/etc/network/interfaces.d', exist_ok=True)
            _write('/etc/network/interfaces.d/kassette', txt)
            run(['ip', 'addr', 'flush', 'dev', iface], check=False)
            run(['ifup', iface], check=False, timeout=90)
        rep['network'] = {'interface': iface, 'mode': n.mode, 'address': n.address}
        if n.mode == 'static' and (n.dns or n.search):
            _write('/etc/resolv.conf', (f'search {" ".join(n.search)}\n' if n.search else '')
                   + ''.join(f'nameserver {d}\n' for d in n.dns))
    return rep


def info() -> dict:
    addrs = []
    out = run(['ip', '-j', '-4', 'addr', 'show', 'scope', 'global'], check=False)
    try:
        import json
        for i in json.loads(out or '[]'):
            for a in i.get('addr_info', []):
                addrs.append({'interface': i['ifname'], 'address': f"{a['local']}/{a['prefixlen']}"})
    except ValueError:
        pass
    up = float(open('/proc/uptime').read().split()[0])
    mem = {}
    for l in open('/proc/meminfo').read().splitlines():
        k, _, v = l.partition(':')
        if k in ('MemTotal', 'MemAvailable'):
            mem[k] = int(v.split()[0]) * 1024
    osname = ''
    try:
        for l in open('/etc/os-release').read().splitlines():
            if l.startswith('PRETTY_NAME='):
                osname = l.split('=', 1)[1].strip('"')
    except OSError:
        pass
    synced = 'yes' in run(['timedatectl', 'show', '-p', 'NTPSynchronized', '--value'], check=False).strip()
    return {'hostname': socket.gethostname(), 'addresses': addrs, 'uptime': int(up),
            'kernel': os.uname().release, 'load': os.getloadavg(), 'os': f'{osname} · Linux {os.uname().release}',
            'mem_total': mem.get('MemTotal'), 'mem_available': mem.get('MemAvailable'), 'time_synced': synced}
