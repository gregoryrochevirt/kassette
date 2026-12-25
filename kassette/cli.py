"""kassette-ctl : console root.

  firstboot        à chaque démarrage (idempotent) : utilisateur et dossiers, certificat autosigné, fichier de
                   configuration du premier démarrage, code d'installation et adresse affichés sur la console
  seal [--poweroff] retire de la machine modèle (construction de l'OVA) secrets, état, clés SSH d'hôte, machine-id
  reset-admin      efface le compte admin : la console affiche un nouveau code d'installation
  status           état du moteur (JSON)
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import secrets
import shutil
import subprocess
import sys

STATE = '/var/lib/kassette'
TLS = f'{STATE}/tls'
ISSUE = '/etc/issue.d/kassette.issue'
FIRST_SOURCES = ('/etc/kassette/install-config.yaml', '/boot/kassette-config.yaml')


def sh(args, check=True, **kw):
    return subprocess.run(args, check=check, text=True, capture_output=True, **kw)


def ensure_user():
    try:
        import pwd
        pwd.getpwnam('kassette')
    except KeyError:
        sh(['adduser', '--system', '--group', '--home', STATE, '--no-create-home', 'kassette'])
    for d, mode in ((STATE, 0o750), (TLS, 0o750)):
        os.makedirs(d, exist_ok=True)
        os.chmod(d, mode)
        shutil.chown(d, 'kassette', 'kassette')
    os.makedirs('/var/lib/kassette/cartridges', exist_ok=True)


def ensure_tls():
    cert, key = f'{TLS}/cert.pem', f'{TLS}/key.pem'
    if os.path.exists(cert) and os.path.exists(key):
        return
    host = os.uname().nodename
    sh(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes',
        '-days', '3650', '-subj', f'/CN={host}', '-addext', f'subjectAltName=DNS:{host},DNS:{host}.local',
        '-keyout', key, '-out', cert])
    for f in (cert, key):
        shutil.chown(f, 'kassette', 'kassette')
        os.chmod(f, 0o640 if f == cert else 0o600)


def ensure_data_disk():
    """Disque des cartouches : un disque supplémentaire vierge (sans table ni système de fichiers) est formaté en
    ext4 « kassette-data » et monté sur /var/lib/kassette/cartridges. Sans disque supplémentaire, les cartouches
    restent sur le disque système. Un disque déjà étiqueté kassette-data (réimport) est seulement monté."""
    mnt = '/var/lib/kassette/cartridges'
    os.makedirs(mnt, exist_ok=True)
    if os.path.ismount(mnt):
        return
    fstab = open('/etc/fstab').read()
    if 'LABEL=kassette-data' not in fstab:
        lab = sh(['blkid', '-L', 'kassette-data'], check=False).stdout.strip()
        if not lab:
            tree = json.loads(sh(['lsblk', '-J', '-b', '-o', 'NAME,TYPE,SIZE,FSTYPE,PTTYPE,MOUNTPOINTS']).stdout)
            free = [d for d in tree['blockdevices'] if d['type'] == 'disk' and not d.get('children')
                    and not d.get('fstype') and not d.get('pttype') and not any(d.get('mountpoints') or [])
                    and not d['name'].startswith(('sr', 'loop', 'fd'))]
            if not free:
                return
            disk = max(free, key=lambda d: int(d['size']))
            sh(['mkfs.ext4', '-q', '-L', 'kassette-data', '-m', '0', f'/dev/{disk["name"]}'])
        with open('/etc/fstab', 'a') as f:
            f.write('LABEL=kassette-data /var/lib/kassette/cartridges ext4 defaults,nofail,noatime 0 2\n')
        subprocess.run(['systemctl', 'daemon-reload'], check=False)
    sh(['mount', mnt], check=False)
    os.chmod(mnt, 0o755)


def guestinfo(key: str) -> str | None:
    for tool in ('vmware-rpctool', '/usr/bin/vmware-rpctool'):
        if shutil.which(tool):
            r = subprocess.run([tool, f'info-get guestinfo.{key}'], text=True, capture_output=True)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip()
    return None


def first_config():
    """Fichier de configuration du premier démarrage, une seule fois : fichier laissé par l'installation, ou
    propriétés OVF / guestinfo « kassette.config » (YAML, ou base64:…) et « kassette.passphrase »."""
    done = f'{STATE}/config-firstboot.json'
    if os.path.exists(done):
        return
    text, source = None, None
    for p in FIRST_SOURCES:
        if os.path.exists(p):
            text, source = open(p, encoding='utf-8').read(), p
            break
    if text is None:
        ovf = ovf_properties()
        v = ovf.get('kassette.config') or guestinfo('kassette.config')
        if v:
            import base64
            text = base64.b64decode(v[7:]).decode() if v.startswith('base64:') else v
            source = 'ovf/guestinfo'
        pp = ovf.get('kassette.passphrase') or guestinfo('kassette.passphrase')
    else:
        pp = guestinfo('kassette.passphrase')
    report = {'source': source, 'applied': False}
    if text:
        try:
            report.update(apply_file(text, pp))
            report['applied'] = True
        except Exception as e:   # compte rendu visible dans l'interface et le journal
            report['error'] = str(e)
            print(f'kassette firstboot: configuration file refused: {e}', file=sys.stderr)
        for p in FIRST_SOURCES:
            if os.path.exists(p):
                os.unlink(p)
    with open(done, 'w') as f:
        json.dump(report, f)
    shutil.chown(done, 'kassette', 'kassette')


def ovf_properties() -> dict:
    env = guestinfo('ovfEnv')
    if not env:
        return {}
    import re
    return {m.group(1): m.group(2) for m in re.finditer(r'oe:key="([^"]+)"\s+oe:value="([^"]*)"', env)}


def apply_file(text: str, passphrase: str | None) -> dict:
    from . import configfile
    from .agent import ops, system
    from .api import store
    cfg, sec = configfile.parse(text, passphrase)
    store.DIR = STATE
    # réseau et système directement (personne n'est connecté)
    rep = {'system': system.apply_system(cfg.system.model_dump(mode='json'), cfg.network.model_dump(mode='json'))}
    from .api.main import ensure_chap, machine_id
    from . import mhvtl
    for lib in cfg.libraries:
        if not lib.serial:
            lib.serial = mhvtl.serial_prefix(machine_id(), lib.id)
    cur = store.load_secrets()
    cur.chap.update(sec.chap)
    if sec.admin_totp and cfg.admin.password_hash:
        cur.admin_totp = sec.admin_totp
    created = ensure_chap(cfg, cur)
    rep['apply'] = ops.apply(cfg.model_dump(mode='json'), cur.chap, force=True, start=False)
    rep['chap_created'] = [{k: v for k, v in c.items() if k != 'secret'} for c in created]
    store.save_secrets(cur)
    store.save_config(cfg)
    for f in ('config.json', 'secrets.json'):
        shutil.chown(f'{STATE}/{f}', 'kassette', 'kassette')
    store.audit('firstboot', 'config.firstboot', {'libraries': [l.name for l in cfg.libraries]})
    shutil.chown(f'{STATE}/audit.jsonl', 'kassette', 'kassette')
    return rep


def issue():
    from .api import store
    store.DIR = STATE
    cfg = store.load_config()
    from .api import auth
    # \4 : adresse IPv4 de la première interface active, résolue par agetty à l'affichage (le bail DHCP arrive
    # souvent après ce service) ; /etc/dhcpcd.exit-hook et if-up.d/kassette-issue relancent agetty --reload.
    lines = ['', '  kassette — virtual LTO tape library', '', '  Web interface: https://\\4/']
    mode = auth.setup_mode()
    if mode == 'code':
        code_p = f'{STATE}/setup-code'
        if not os.path.exists(code_p) or not open(code_p).read().strip():
            # écrit sur disque avant affichage (fsync + renommage) : un arrêt brutal ne laisse pas un fichier vide
            code = '-'.join(secrets.token_hex(2).upper() for _ in range(3))
            tmp = code_p + '.tmp'
            with open(tmp, 'w') as f:
                f.write(code + '\n')
                f.flush()
                os.fsync(f.fileno())
            shutil.chown(tmp, 'kassette', 'kassette')
            os.chmod(tmp, 0o640)
            os.replace(tmp, code_p)
        lines.append(f'  Setup code:    {open(code_p).read().strip()}')
    elif mode == 'password':
        lines.append(f'  Sign in as {cfg.admin.username} (account from the configuration file), then enrol TOTP.')
    lines += ['', '']
    os.makedirs('/etc/issue.d', exist_ok=True)
    with open(ISSUE, 'w') as f:
        f.write('\n'.join(lines))
    subprocess.run(['agetty', '--reload'], check=False, capture_output=True)


def cmd_firstboot(_a):
    if not glob.glob('/etc/ssh/ssh_host_*_key'):   # copie d'OVA : clés d'hôte propres à la machine
        subprocess.run(['ssh-keygen', '-A'], check=False, capture_output=True)
        subprocess.run(['systemctl', 'try-restart', 'ssh'], check=False)
    ensure_user()
    ensure_data_disk()
    ensure_tls()
    first_config()
    issue()


def zero_free(mount):
    """Remplit l'espace libre d'un système de fichiers de zéros (fichier temporaire jusqu'à ENOSPC), puis l'efface."""
    import errno
    p = os.path.join(mount, '.kassette-zero')
    z = bytes(4 << 20)
    try:
        with open(p, 'wb', buffering=0) as f:
            try:
                while True:
                    f.write(z)
            except OSError as e:
                if e.errno != errno.ENOSPC:
                    raise
            os.fsync(f.fileno())
    finally:
        if os.path.exists(p):
            os.unlink(p)
        os.sync()


def cmd_seal(a):
    for s in ('kassette-api', 'kassette-agent', 'mhvtl.target'):
        subprocess.run(['systemctl', 'stop', s], check=False)
    for p in glob.glob(f'{STATE}/*'):
        if p.endswith('/cartridges'):
            for c in glob.glob(p + '/*'):
                shutil.rmtree(c, ignore_errors=True)
            continue
        shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.unlink(p)
    for f in glob.glob('/etc/mhvtl/library_contents.*') + ['/etc/mhvtl/fabrics.conf', ISSUE]:
        if os.path.exists(f):
            os.unlink(f)
    with open('/etc/mhvtl/device.conf', 'w') as f:
        f.write('VERSION: 5\n\n')
    for f in glob.glob('/etc/ssh/ssh_host_*'):
        os.unlink(f)
    for f in glob.glob('/home/kassette-ops/.ssh/authorized_keys') + ['/etc/sudoers.d/kassette-ops']:
        if os.path.exists(f):
            os.unlink(f)
    subprocess.run(['passwd', '-l', 'kassette-ops'], check=False, capture_output=True)
    open('/etc/machine-id', 'w').close()
    if os.path.exists('/var/lib/dbus/machine-id'):
        os.unlink('/var/lib/dbus/machine-id')
    # journaux de la construction (adresses du réseau de construction, connexions SSH) : journald passe en mémoire
    # jusqu'à l'arrêt (consigne dans /run, perdue au redémarrage : le premier démarrage de l'appliance journalise de
    # nouveau sur disque), puis journaux sur disque, journaux de l'installateur et baux DHCP effacés
    os.makedirs('/run/systemd/journald.conf.d', exist_ok=True)
    with open('/run/systemd/journald.conf.d/kassette-seal.conf', 'w') as f:
        f.write('[Journal]\nStorage=volatile\n')
    subprocess.run(['systemctl', 'restart', 'systemd-journald'], check=False)
    shutil.rmtree('/var/log/installer', ignore_errors=True)
    for d in glob.glob('/var/log/journal/*'):
        shutil.rmtree(d, ignore_errors=True)
    for f in glob.glob('/var/log/vmware-*.log*'):
        os.unlink(f)
    for f in ('/var/log/wtmp', '/var/log/btmp', '/var/log/lastlog'):
        if os.path.exists(f):
            open(f, 'w').close()
    # fichiers de l'installateur (dont la clé SSH de la machine de construction)
    shutil.rmtree('/var/cache/kassette-install', ignore_errors=True)
    # baux DHCP et identité dhcpcd (DUID, secret des adresses stables) : propres à chaque appliance. dhcpcd est
    # arrêté d'abord (carte déconfigurée : sinon il réécrit bail et resolv.conf du réseau de construction à l'arrêt,
    # après la remise à zéro de l'espace libre) ; resolv.conf vidé (DHCP ou fichier de configuration au démarrage).
    # La session SSH tombe : lancer le scellement hors session (systemd-run, ou console).
    # (ifdown puis dhcpcd --exit ne suffisent pas toujours : les annonces IPv6 font réécrire resolv.conf ; tout
    # processus dhcpcd restant est arrêté)
    subprocess.run(['ifdown', '--force', '-a', '--exclude=lo'], check=False, capture_output=True)
    subprocess.run(['dhcpcd', '--exit'], check=False, capture_output=True)
    subprocess.run(['pkill', '-KILL', '-x', 'dhcpcd'], check=False, capture_output=True)
    open('/etc/resolv.conf', 'w').close()
    for f in glob.glob('/var/lib/dhcp/*.leases') + glob.glob('/var/lib/dhcpcd/*'):
        os.unlink(f)
    # blocs libérés : les fichiers effacés (journaux, baux) restent lisibles dans l'espace libre du disque exporté ;
    # l'espace libre de / et /boot est réécrit à zéro (zéros compressés dans l'OVA), puis rendu à l'hyperviseur
    # (les blocs réservés d'ext4, inaccessibles même à root, sont libérés le temps de la remise à zéro)
    resv = glob.glob('/sys/fs/ext4/*/reserved_clusters')
    avant = {f: open(f).read().strip() for f in resv}

    def reserve(f, v):
        try:
            with open(f, 'w') as x:
                x.write(v)
        except OSError:
            pass
    for f in resv:
        reserve(f, '0')
    for m in ('/', '/boot'):
        zero_free(m)
    for f, v in avant.items():
        reserve(f, v)
    subprocess.run(['fstrim', '-av'], check=False, capture_output=True)
    # version de l'appliance (affichée dans À propos) : paquet kassette et date du scellement de l'OVA
    import datetime
    from . import __version__
    os.makedirs('/etc/kassette', exist_ok=True)
    with open('/etc/kassette/appliance.json', 'w') as f:
        json.dump({'version': __version__, 'sealed': datetime.date.today().isoformat()}, f)
    print('sealed')
    if a.poweroff:
        subprocess.run(['systemctl', 'poweroff'])


def cmd_start_libraries(_a):
    from .agent import ops
    print(json.dumps(ops.ensure_running()))


def cmd_reset_admin(_a):
    from .api import store
    store.DIR = STATE
    cfg = store.load_config()
    cfg.admin.password_hash = None
    store.save_config(cfg)
    sec = store.load_secrets()
    sec.admin_totp = None
    store.save_secrets(sec)
    for f in ('config.json', 'secrets.json'):
        shutil.chown(f'{STATE}/{f}', 'kassette', 'kassette')
    store.audit('console', 'auth.reset-admin', {})
    issue()
    print(open(ISSUE).read())


def cmd_status(_a):
    from .api import agent
    print(json.dumps(agent.call('status'), indent=1))


def main():
    p = argparse.ArgumentParser(prog='kassette-ctl')
    s = p.add_subparsers(dest='cmd', required=True)
    s.add_parser('firstboot')
    x = s.add_parser('seal')
    x.add_argument('--poweroff', action='store_true')
    s.add_parser('reset-admin')
    s.add_parser('status')
    s.add_parser('start-libraries')
    a = p.parse_args()
    if os.geteuid() != 0:
        sys.exit('kassette-ctl: root required')
    {'firstboot': cmd_firstboot, 'seal': cmd_seal, 'reset-admin': cmd_reset_admin, 'status': cmd_status,
     'start-libraries': cmd_start_libraries}[a.cmd](a)


if __name__ == '__main__':
    main()
