"""kassette-ctl : commandes de la console (root ; le compte console kassette-ops les lance par sudo).

  firstboot          à chaque démarrage (idempotent) : utilisateur et dossiers, fichier de configuration ou
                     propriétés OVF du premier démarrage, certificat autosigné, bannière de la console
  reset-admin        efface le mot de passe et le secret TOTP du compte admin, ferme les sessions, affiche un nouveau
                     code d'enrôlement (procédure de secours)
  enroll-code [--new] affiche (ou renouvelle) le code d'enrôlement tant qu'aucun compte n'existe
  version            version de kassette
  seal [--poweroff]  retire de la machine modèle (construction de l'OVA) secrets, état, clés SSH d'hôte, machine-id
  status             état du moteur (JSON)
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import secrets
import shutil
import subprocess
import sys

STATE = '/var/lib/kassette'
TLS = f'{STATE}/tls'
ISSUE = '/etc/issue.d/kassette.issue'
CONSOLE_USER = 'kassette-ops'
# propriétés OVF communes des appliances (préfixe kassette.), lues au premier démarrage sans fichier de configuration
OVF_COMMUNES = ('hostname', 'ntp', 'ip', 'gateway', 'dns', 'domain', 'admin_user', 'admin_password', 'admin_totp')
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


def _own(*names):
    """Fichiers d'état écrits par root : rendus à l'utilisateur kassette (l'API les lit et les réécrit)."""
    for n in names:
        p = f'{STATE}/{n}'
        if os.path.exists(p):
            shutil.chown(p, 'kassette', 'kassette')


def ensure_tls():
    """Certificat autosigné de l'interface : nom d'hôte, et nom complet quand un domaine de recherche est réglé."""
    cert, key = f'{TLS}/cert.pem', f'{TLS}/key.pem'
    if os.path.exists(cert) and os.path.exists(key):
        return
    host = os.uname().nodename
    names = [host, f'{host}.local']
    try:
        from .api import store
        store.DIR = STATE
        names += [f'{host}.{d}' for d in store.load_config().network.search[:1]]
    except Exception:
        pass
    sh(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes',
        '-days', '3650', '-subj', f'/CN={names[-1] if len(names) > 2 else host}',
        '-addext', 'subjectAltName=' + ','.join(f'DNS:{n}' for n in names), '-keyout', key, '-out', cert])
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
    """Premier démarrage, une seule fois : fichier laissé par l'installation, ou propriété OVF / guestinfo
    « kassette.config » (YAML, ou base64:…) et « kassette.passphrase » ; sans fichier, propriétés OVF communes
    (nom d'hôte, NTP, réseau, compte administrateur, double authentification). Le fichier est prioritaire."""
    done = f'{STATE}/config-firstboot.json'
    if os.path.exists(done):
        return
    text, source = None, None
    for p in FIRST_SOURCES:
        if os.path.exists(p):
            text, source = open(p, encoding='utf-8').read(), p
            break
    ovf = ovf_properties()
    if text is None:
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
    else:
        props = {k: ovf.get(f'kassette.{k}', '') for k in OVF_COMMUNES}
        if any((v or '').strip() for v in props.values()):
            report['source'] = 'ovf-properties'
            try:
                cfg, admin = config_ovf(props)
                net = any(props[k].strip() for k in ('ip', 'gateway', 'dns', 'domain')) or '.' in props['hostname']
                report.update(apply_config(cfg, None, network=net))
                report['applied'] = True
                report['admin'] = admin_ovf(admin)
            except Exception as e:
                report['error'] = str(e)
                print(f'kassette firstboot: OVF properties refused: {e}', file=sys.stderr)
    with open(done, 'w') as f:
        json.dump(report, f)
    shutil.chown(done, 'kassette', 'kassette')


def vrai(v: str | None) -> bool:
    """Booléen OVF : « true » / « True » (client vSphere) ; toute autre valeur = faux."""
    return (v or '').strip().lower() in ('true', '1', 'yes', 'oui', 'on')


def _liste(v: str | None) -> list[str]:
    return [x for x in re.split(r'[\s,;]+', v or '') if x]


def config_ovf(props: dict):
    """Document kassette-config tiré des propriétés OVF communes (sans préfixe) et compte administrateur demandé.

    Renvoie (Config, admin) ; admin = {'username', 'password', 'totp', 'refused'} : 'refused' = clé du message commun
    (identifiant ou mot de passe refusé : code d'enrôlement sur la console). Le mot de passe n'est gardé que sous forme
    d'empreinte scrypt ; le mot de passe en clair ne sert qu'au compte console."""
    from . import crypto
    from .model import USER_RE, Config
    v = {k: (props.get(k) or '').strip() for k in OVF_COMMUNES}
    d: dict = {'meta': {'comment': 'OVF properties'}}
    sy: dict = {}
    search = _liste(v['domain'])
    if v['hostname']:
        h = v['hostname'].lower().rstrip('.')
        short, _, dom = h.partition('.')
        sy['hostname'] = short
        if dom and not search:
            search = [dom]
    if v['ntp']:
        sy['ntp'] = _liste(v['ntp'])
    if sy:
        d['system'] = sy
    if v['ip']:
        d['network'] = {'mode': 'static', 'address': v['ip'], 'gateway': v['gateway'] or None,
                        'dns': _liste(v['dns']), 'search': search}
    elif v['dns'] or search or v['gateway']:
        d['network'] = {'mode': 'dhcp', 'dns': _liste(v['dns']), 'search': search}
    admin = {'username': v['admin_user'] or 'kassette-admin', 'password': v['admin_password'] or None,
             'totp': vrai(v['admin_totp']), 'refused': None}
    if not re.fullmatch(USER_RE, admin['username']):
        if admin['password']:
            admin['refused'] = 'compte.identifiant'
        admin['username'] = 'kassette-admin'
    elif admin['password'] and len(admin['password']) < 12:
        admin['refused'] = 'compte.mdp_court'
    d['admin'] = {'username': admin['username'], 'totp': admin['totp']}
    if admin['password'] and not admin['refused']:
        d['admin']['password_hash'] = crypto.hash_password(admin['password'])
    return Config.model_validate(d), admin


def admin_ovf(admin: dict) -> dict:
    """Suites du compte de l'OVF : marque « mot de passe de l'OVF » (changement proposé à la première connexion) et
    compte console kassette-ops avec le même mot de passe (secours : console, puis sudo kassette-ctl reset-admin).
    Compte rendu sans secret."""
    out = {'username': admin['username'], 'totp': admin['totp'], 'refused': admin['refused'], 'console': False}
    if not admin['password'] or admin['refused']:
        return out
    from .api import store
    store.DIR = STATE
    d = store.read_json('auth.json', {}) or {}
    d['ovf_password'] = True
    d['wizard'] = 'pending'          # assistant : étapes Machine, Accès centralisé, Terminé à la première connexion
    d['wizard_steps'] = ['account'] + (['totp'] if admin['totp'] else []) + ['machine', 'access', 'done']
    store.write_json('auth.json', d)
    _own('auth.json')
    try:
        subprocess.run(['id', CONSOLE_USER], check=True, capture_output=True)
        subprocess.run(['chpasswd'], input=f'{CONSOLE_USER}:{admin["password"]}\n', text=True, check=True,
                       capture_output=True)
        subprocess.run(['usermod', '-U', CONSOLE_USER], check=False, capture_output=True)
        out['console'] = True
    except (OSError, subprocess.CalledProcessError) as e:
        print(f'kassette firstboot: console account {CONSOLE_USER} unchanged: {e}', file=sys.stderr)
    return out


def ovf_properties(env: str | None = None) -> dict:
    """Propriétés de l'environnement OVF (guestinfo.ovfEnv) : valeurs XML décodées (&amp;, &lt;, &quot;…)."""
    env = guestinfo('ovfEnv') if env is None else env
    if not env:
        return {}
    import html
    return {html.unescape(m.group(1)): html.unescape(m.group(2))
            for m in re.finditer(r'oe:key="([^"]+)"\s+oe:value="([^"]*)"', env)}


def apply_file(text: str, passphrase: str | None) -> dict:
    from . import configfile
    cfg, sec = configfile.parse(text, passphrase)
    return apply_config(cfg, sec)


def apply_config(cfg, sec, network: bool = True) -> dict:
    """Document appliqué au premier démarrage (personne n'est connecté) : système et réseau directement, puis
    bibliothèques (s'il y en a), configuration et secrets enregistrés."""
    from .agent import ops, system
    from .api import store
    from .model import Secrets
    sec = sec or Secrets()
    store.DIR = STATE
    # réseau et système directement (personne n'est connecté)
    rep = {'system': system.apply_system(cfg.system.model_dump(mode='json'),
                                         cfg.network.model_dump(mode='json') if network else None)}
    from .api.main import ensure_chap, machine_id
    from . import mhvtl
    for lib in cfg.libraries:
        if not lib.serial:
            lib.serial = mhvtl.serial_prefix(machine_id(), lib.id)
    cur = store.load_secrets()
    cur.chap.update(sec.chap)
    if sec.admin_totp and cfg.admin.password_hash:
        cur.admin_totp = sec.admin_totp
    for k in ('oidc_secret', 'ad_password', 'smtp_password', 'smtp_oauth_refresh'):
        if getattr(sec, k):
            setattr(cur, k, getattr(sec, k))
    cur.accounts_totp.update(sec.accounts_totp)
    # envoi syslog et clés SSH du compte de maintenance du fichier
    from .agent import admin as agent_admin
    for name, fn, arg, on in (('syslog', agent_admin.syslog_apply, cfg.syslog, cfg.syslog.enabled),
                              ('ssh', agent_admin.ssh_keys_apply, cfg.access, bool(cfg.access.ssh_keys))):
        if not on:
            continue
        try:
            rep[name] = fn(arg.model_dump(mode='json'))
        except Exception as e:
            rep[name] = {'error': str(e)}
    created = ensure_chap(cfg, cur)
    if cfg.libraries:
        rep['apply'] = ops.apply(cfg.model_dump(mode='json'), cur.chap, force=True, start=False)
    rep['chap_created'] = [{k: v for k, v in c.items() if k != 'secret'} for c in created]
    store.save_secrets(cur)
    store.save_config(cfg)
    for f in ('config.json', 'secrets.json'):
        shutil.chown(f'{STATE}/{f}', 'kassette', 'kassette')
    store.audit('firstboot', 'config.firstboot', {'libraries': [l.name for l in cfg.libraries]})
    shutil.chown(f'{STATE}/audit.jsonl', 'kassette', 'kassette')
    return rep


def new_code() -> str:
    """Code d'enrôlement XXXX-XXXX-XXXX-XXXX (16 hexadécimaux majuscules), écrit avant affichage (fsync + renommage :
    un arrêt brutal ne laisse pas un fichier vide)."""
    code = '-'.join(secrets.token_hex(2).upper() for _ in range(4))
    code_p = f'{STATE}/setup-code'
    tmp = code_p + '.tmp'
    with open(tmp, 'w') as f:
        f.write(code + '\n')
        f.flush()
        os.fsync(f.fileno())
    shutil.chown(tmp, 'kassette', 'kassette')
    os.chmod(tmp, 0o640)
    os.replace(tmp, code_p)
    return code


def cert_fingerprint() -> str | None:
    r = subprocess.run(['openssl', 'x509', '-noout', '-fingerprint', '-sha256', '-in', f'{TLS}/cert.pem'],
                       text=True, capture_output=True)
    return r.stdout.strip().split('=', 1)[1] if r.returncode == 0 and '=' in r.stdout else None


def issue_text(version: str, fingerprint: str | None, username: str, mode: str, code: str | None,
               refused: str | None = None) -> str:
    """Bannière de la console, français / anglais (règle commune des appliances, § 3.1). « \\4 » : adresse IPv4
    résolue par agetty à l'affichage (le bail DHCP arrive souvent après ce service)."""
    from . import messages
    lines = ['', f'kassette {version}', 'Administration : https://\\4/']
    if fingerprint:
        lines.append(f'Empreinte du certificat / certificate fingerprint : {fingerprint}')
    lines.append(f'Compte administrateur / administrator account : {username}')
    if refused and mode == 'code':
        r_fr, r_en = messages.MSG[refused]
        lines += [messages.text('console.ovf_refuse', 'fr', raison=r_fr.rstrip('.')),
                  messages.text('console.ovf_refuse', 'en', reason=r_en.rstrip('.'))]
    if mode == 'code' and code:
        lines.append(f'Code d\'enrôlement / enrolment code : {code}')
    elif mode == 'password':
        lines += ['Première connexion : identifiant + mot de passe, puis double authentification (QR code).',
                  'First sign-in: user name + password, then two-factor authentication (QR code).']
    lines += [f'Mot de passe oublié / forgotten password : connexion console {CONSOLE_USER}, puis '
              f'« sudo kassette-ctl reset-admin »', '', '']
    return '\n'.join(lines)


def issue():
    """Bannière /etc/issue.d/kassette.issue, réécrite à chaque démarrage, après la création du compte et après
    reset-admin ; /etc/dhcpcd.exit-hook et if-up.d/kassette-issue relancent agetty --reload à chaque bail."""
    from . import __version__
    from .api import auth, store
    store.DIR = STATE
    cfg = store.load_config()
    mode = auth.setup_mode()
    code = None
    if mode == 'code':
        code = auth.setup_code() or new_code()
    fb = store.read_json('config-firstboot.json', {}) or {}
    refused = (fb.get('admin') or {}).get('refused')
    os.makedirs('/etc/issue.d', exist_ok=True)
    with open(ISSUE, 'w', encoding='utf-8') as f:
        f.write(issue_text(__version__, cert_fingerprint(), cfg.admin.username, mode, code, refused))
    subprocess.run(['agetty', '--reload'], check=False, capture_output=True)


def cmd_firstboot(_a):
    if not glob.glob('/etc/ssh/ssh_host_*_key'):   # copie d'OVA : clés d'hôte propres à la machine
        subprocess.run(['ssh-keygen', '-A'], check=False, capture_output=True)
        subprocess.run(['systemctl', 'try-restart', 'ssh'], check=False)
    ensure_user()
    ensure_data_disk()
    first_config()     # avant le certificat : nom d'hôte des propriétés OVF ou du fichier
    ensure_tls()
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
    # accès de construction retirés : clé SSH, sudo complet (kassette-ops-build), groupe sudo de l'installateur ; le
    # compte console garde seulement /etc/sudoers.d/kassette-ops (paquet : kassette-ctl) et reste sans mot de passe
    # jusqu'au premier démarrage (propriété OVF kassette.admin_password)
    for f in glob.glob('/home/kassette-ops/.ssh/authorized_keys') + ['/etc/sudoers.d/kassette-ops-build']:
        if os.path.exists(f):
            os.unlink(f)
    subprocess.run(['gpasswd', '-d', CONSOLE_USER, 'sudo'], check=False, capture_output=True)
    subprocess.run(['usermod', '-p', '!*', CONSOLE_USER], check=False, capture_output=True)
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
    # rsyslog (dépendance du syslog distant) écrit aussi le journal en clair dans /var/log : arrêté, fichiers effacés
    subprocess.run(['systemctl', 'stop', 'rsyslog.service', 'syslog.socket'], check=False, capture_output=True)
    for pat in ('syslog', 'messages', 'auth.log', 'kern.log', 'cron.log', 'user.log', 'daemon.log', 'mail.*', 'debug'):
        for f in glob.glob('/var/log/' + pat) + glob.glob('/var/log/' + pat + '.*'):
            if os.path.isfile(f):
                os.unlink(f)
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
    """Secours (console) : mot de passe et secret TOTP du compte admin effacés, sessions fermées, nouveau code
    d'enrôlement affiché et écrit sur la bannière. Identifiant gardé (prérempli à l'enrôlement)."""
    from . import messages
    from .api import auth, store
    store.DIR = STATE
    cfg = store.load_config()
    cfg.admin.password_hash = None
    store.save_config(cfg)
    sec = store.load_secrets()
    sec.admin_totp = None
    store.save_secrets(sec)
    for f in ('setup-code', 'setup-pending.json', 'totp-pending.json'):
        store.remove(f)
    d = store.read_json('auth.json', {}) or {}
    d.pop('ovf_password', None)
    d['generation'] = int(d.get('generation', 1)) + 1      # sessions ouvertes fermées
    store.write_json('auth.json', d)
    _own('config.json', 'secrets.json', 'auth.json')
    store.audit('console', 'admin.reset', {'username': cfg.admin.username}, method='console')
    _own('audit.jsonl')
    code = new_code()
    issue()
    print(messages.text('console.reset', 'fr', code=code))
    print(messages.text('console.reset', 'en', code=code))
    print(f'https://{(sh(["hostname", "-I"], check=False).stdout.split() or ["<adresse>"])[0]}/')


def cmd_enroll_code(a):
    from . import messages
    from .api import auth, store
    store.DIR = STATE
    if auth.setup_mode() != 'code':
        sys.exit(messages.bilingue('enrol.deja_fait'))
    code = new_code() if a.new or not auth.setup_code() else auth.setup_code()
    if a.new:
        store.remove('setup-pending.json')
    issue()
    print(code)


def cmd_version(_a):
    from . import __version__
    print(f'kassette {__version__}')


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
    x = s.add_parser('enroll-code')
    x.add_argument('--new', action='store_true')
    s.add_parser('version')
    s.add_parser('status')
    s.add_parser('start-libraries')
    a = p.parse_args()
    if a.cmd == 'version':
        return cmd_version(a)
    if os.geteuid() != 0:
        sys.exit('kassette-ctl: root required (sudo kassette-ctl …)')
    {'firstboot': cmd_firstboot, 'seal': cmd_seal, 'reset-admin': cmd_reset_admin, 'status': cmd_status,
     'start-libraries': cmd_start_libraries, 'enroll-code': cmd_enroll_code}[a.cmd](a)


if __name__ == '__main__':
    main()
