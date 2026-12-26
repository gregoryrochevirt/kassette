"""Sauvegarde de l'application kassette (norme commune docs/norme-sauvegarde-applis.md, module kassette.appbackup).

Le fichier de sauvegarde (.kbak) n'est pas le fichier de configuration (kassette-config) : la configuration décrit
une installation, la sauvegarde remet l'appliance exactement dans son état.

Contenu du fichier (sous data/) :
  api/config.json         configuration complète, emplacements des cartouches recalés sur l'inventaire réel
                          (bibliothèques, lecteurs, cartouches et codes-barres, numéros de série, porte, initiateurs,
                          comptes, accès, alertes, syslog, export iSCSI, système, réseau) ;
  api/secrets.json        secrets (TOTP des comptes, secrets CHAP, mots de passe AD / SMTP, jeton OAuth) ;
  api/session.key         clé de signature des sessions ; api/auth.json (état des comptes, assistant) ;
  api/tokens.json         jetons d'API ; api/audit.jsonl (journal d'audit chaîné) ;
  api/*-state.json        état des alertes, des mises à jour, des sauvegardes ; api/config-firstboot.json ;
  api/appbackup*.json     réglages de la sauvegarde planifiée et leurs secrets ;
  api/tls/cert.pem, key.pem   certificat HTTPS et sa clé ;
  mhvtl/…                 fichiers de mhVTL (copie de contrôle, régénérés à la restauration) ;
  cartridges/<id>/<code>/… données des cartouches, seulement avec l'option « inclure les données des cartouches ».
Exclus : paquets de mise à jour déposés, fichiers .kbak locaux, demandes en cours (enrôlement, TOTP).

kassette n'a pas de clé maîtresse : ses secrets sont dans des fichiers 0600 de l'utilisateur kassette
(secrets.json). Le mot de passe de la destination et la phrase de passe des sauvegardes planifiées suivent le même
mécanisme, dans appbackup-secrets.json (0600), jamais renvoyés par l'API.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import socket
import syslog
import threading
import time

from .. import __version__
from .. import appbackup as ab
from ..model import Config, Secrets
from . import agent, auth, store

APPLI = 'kassette'
STATE_FILES = ('config.json', 'secrets.json', 'session.key', 'auth.json', 'tokens.json', 'audit.jsonl',
               'alerts-state.json', 'updates-state.json', 'config-firstboot.json',
               'appbackup.json', 'appbackup-secrets.json', 'appbackup-state.json')
TLS_FILES = ('tls/cert.pem', 'tls/key.pem')
MODES = {'config.json': 0o640, 'tls/cert.pem': 0o640}
TRANSIENT = ('setup-code', 'setup-pending.json', 'totp-pending.json')
OPTION_CARTOUCHES = 'cartouches'
RUN_LOCK = threading.Lock()


def local_dir() -> str:
    d = os.path.join(store.DIR, 'appbackup')
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def hostname() -> str:
    return socket.gethostname().split('.')[0] or 'kassette'


# ---------------------------------------------------------------- réglages et secrets

def settings() -> dict:
    r = store.read_json('appbackup.json')
    if not r:
        return ab.reglages_defaut()
    try:
        return ab.valider_reglages(r)
    except ab.ErreurSauvegarde:
        return ab.reglages_defaut()


def secrets() -> dict:
    return store.read_json('appbackup-secrets.json', {}) or {}


def save_settings(body: dict) -> dict:
    """body : réglages (valider_reglages) + password / passphrase (None : inchangé ; '' : effacé)."""
    r = ab.valider_reglages(body)
    sec = secrets()
    for champ, cle in (('password', 'destination_password'), ('passphrase', 'passphrase')):
        v = body.get(champ)
        if v is None:
            continue
        if v == '':
            sec.pop(cle, None)
        else:
            if champ == 'passphrase':
                ab.verifier_phrase(v)
            elif len(v) > 500:
                raise ab.ErreurSauvegarde('champ', champ='password')
            sec[cle] = v
    if r['actif'] and not sec.get('passphrase'):
        raise auth.kerr(422, 'sauvegarde.phrase_absente')
    store.write_json('appbackup-secrets.json', sec)
    store.write_json('appbackup.json', r, 0o640)
    # prochaine échéance comptée à partir de maintenant (pas de lancement immédiat après une modification)
    st = run_state()
    st['last_attempt'] = int(time.time())
    store.write_json('appbackup-state.json', st, 0o640)
    return r


def public_settings() -> dict:
    sec = secrets()
    return dict(settings(), password_set=bool(sec.get('destination_password')),
                passphrase_set=bool(sec.get('passphrase')))


def destination(r: dict | None = None, password: str | None = None) -> ab.Destination:
    r = r or settings()
    pw = password if password is not None else secrets().get('destination_password', '')
    return ab.Destination(r['destination'], pw, dossier_etat=store.DIR)


def run_state() -> dict:
    return store.read_json('appbackup-state.json', {}) or {}


def summary() -> dict:
    """Tableau de bord : dernière réussite, dernier échec, prochaine échéance (sans secret)."""
    r, st = settings(), run_state()
    nxt = ab.prochaine_echeance(r, _dt.datetime.now().astimezone())
    return {'enabled': r['actif'], 'next': int(nxt.timestamp()) if nxt else None,
            'destination': destination(r).decrire() if r['destination'].get('hote') else None,
            'last': st.get('last'), 'last_ok': st.get('last_ok'), 'last_error': st.get('last_error'),
            'running': bool(st.get('running')) and RUN_LOCK.locked()}


# ---------------------------------------------------------------- préparation (collecte de l'état)

def _copier(src: str, dst: str):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)
    os.chmod(dst, 0o600)


def preparer(dossier: str, cartouches: bool) -> dict:
    """Range tout l'état sous `dossier` (données de la sauvegarde) ; rend l'extra du fichier."""
    from .main import sync_positions
    api = os.path.join(dossier, 'api')
    os.makedirs(os.path.join(api, 'tls'))
    with store.LOCK:
        cfg = store.load_config()
        try:
            cfg = sync_positions(cfg)           # emplacements réels des cartouches (porte, lecteurs, rangées)
        except Exception:                       # moteur arrêté : configuration enregistrée telle quelle
            pass
        d = cfg.model_dump(mode='json', exclude_none=True)
        d.pop('secrets', None)
        with open(os.path.join(api, 'config.json'), 'w', encoding='utf-8') as f:
            json.dump(d, f, indent=1, ensure_ascii=False)
        for n in STATE_FILES[1:] + TLS_FILES:
            p = os.path.join(store.DIR, n)
            if os.path.isfile(p):
                _copier(p, os.path.join(api, n))
    rep = agent.call('appbackup_export', dossier=dossier, cartridges=cartouches,
                     libraries=[lib.id for lib in cfg.libraries], timeout=3600)
    return {'cartridges_data': cartouches, 'libraries': [{'id': l.id, 'name': l.name, 'serial': l.serial,
                                                          'cartridges': len(l.cartridges)} for l in cfg.libraries],
            'mhvtl': rep.get('mhvtl', []), 'cartridges_copied': rep.get('cartridges', 0),
            'cartridge_bytes': rep.get('cartridge_bytes', 0)}


def creer(phrase: str, cartouches: bool) -> dict:
    return ab.sauvegarder(appli=APPLI, version=__version__, hote=hostname(), phrase=phrase,
                          preparer=lambda d: preparer(d, cartouches), dossier_sortie=local_dir())


def retention_locale(garder: int) -> list[str]:
    d = local_dir()
    partis = ab.a_supprimer(sorted(os.listdir(d)), APPLI, hostname(), garder)
    for n in partis:
        os.unlink(os.path.join(d, n))
    return partis


def local_files() -> list[dict]:
    out = []
    d = local_dir()
    for n in sorted(os.listdir(d), reverse=True):
        p = os.path.join(d, n)
        if not ab.NOM_RE.match(n) or not os.path.isfile(p):
            continue
        try:
            e = ab.lire_entete(p)
            out.append({'nom': n, 'taille': e['taille'], 'app': e['app'], 'version': e['version'],
                        'created': e['created'], 'host': e['host']})
        except ab.ErreurSauvegarde as x:
            out.append({'nom': n, 'taille': os.path.getsize(p), 'error': x.code})
    return out


def local_path(nom: str) -> str:
    p = os.path.join(local_dir(), ab.nom_valide(nom))
    if not os.path.isfile(p):
        raise auth.kerr(404, 'sauvegarde.introuvable')
    return p


# ---------------------------------------------------------------- lancement

def _etat(**kw):
    st = run_state()
    st.update(kw)
    store.write_json('appbackup-state.json', st, 0o640)


def lancer(trigger: str, actor: str, ip: str | None = None, phrase: str | None = None, envoyer: bool | None = None,
           cartouches: bool | None = None) -> dict:
    """Crée un fichier .kbak, l'envoie à la destination (planifiée, ou manuelle si envoyer), applique la rétention.
    Une seule sauvegarde à la fois. Résultat (réussite ou échec) dans appbackup-state.json et au journal d'audit ;
    un échec est aussi écrit dans syslog en erreur et remonte comme problème (alertes par e-mail)."""
    if not RUN_LOCK.acquire(blocking=False):
        raise auth.kerr(409, 'sauvegarde.en_cours')
    t0 = time.time()
    try:
        r = settings()
        phrase = phrase or secrets().get('passphrase')
        if not phrase:
            raise auth.kerr(409, 'sauvegarde.phrase_absente')
        if cartouches is None:
            cartouches = bool(r['options'].get(OPTION_CARTOUCHES))
        envoyer = (trigger == 'scheduled') if envoyer is None else envoyer
        _etat(running={'since': int(t0), 'trigger': trigger})
        res = {'trigger': trigger, 'ts': int(t0), 'actor': str(actor)}
        try:
            info = creer(phrase, cartouches)
            res.update(file=info['fichier'], size=info['taille'], elements=info['elements'], cartridges=cartouches)
            if envoyer:
                if not r['destination'].get('hote'):
                    raise auth.kerr(409, 'sauvegarde.destination_absente')
                dst = destination(r)
                dst.envoyer(info['chemin'], info['fichier'])
                res['destination'] = dst.decrire()
                res['removed_remote'] = dst.appliquer_retention(APPLI, hostname(), r['retention'])
            res['removed_local'] = retention_locale(r['retention'])
            res.update(ok=True, duration=round(time.time() - t0, 1))
            _etat(running=None, last=res, last_ok=res)
            store.audit(actor, 'appbackup.run', {k: res.get(k) for k in ('trigger', 'file', 'size', 'destination',
                                                                           'removed_remote', 'cartridges')},
                        ip, method='system' if trigger == 'scheduled' else None)
            return res
        except Exception as e:
            err = e.message('en') if isinstance(e, ab.ErreurSauvegarde) else \
                (_detail(e.detail) if hasattr(e, 'detail') else f'{type(e).__name__}: {e}')
            res.update(ok=False, error=err, error_fr=e.message('fr') if isinstance(e, ab.ErreurSauvegarde) else err,
                       duration=round(time.time() - t0, 1))
            _etat(running=None, last=res, last_error=res)
            store.audit(actor, 'appbackup.run.failed', {'trigger': trigger, 'error': err}, ip,
                        method='system' if trigger == 'scheduled' else None)
            try:
                syslog.openlog('kassette-appbackup')
                syslog.syslog(syslog.LOG_ERR, f'application backup failed ({trigger}): {err}')
            except Exception:
                pass
            raise
    finally:
        RUN_LOCK.release()


def _detail(d) -> str:
    if isinstance(d, dict) and d.get('key'):
        from .. import messages
        return messages.text(d['key'], 'en', **(d.get('params') or {}))
    return str(d)


def lancer_en_fond(trigger: str, actor: str, ip: str | None, **kw):
    if RUN_LOCK.locked():
        raise auth.kerr(409, 'sauvegarde.en_cours')

    def f():
        try:
            lancer(trigger, actor, ip, **kw)
        except Exception:
            pass            # résultat dans appbackup-state.json et au journal d'audit
    threading.Thread(target=f, name='kassette-appbackup-run', daemon=True).start()


def tick(maintenant: _dt.datetime | None = None) -> bool:
    """Sauvegarde planifiée : lancée si une échéance est passée depuis la dernière tentative (une seule fois après
    un arrêt de l'appliance, sans rattrapage multiple)."""
    maintenant = maintenant or _dt.datetime.now().astimezone()
    r = settings()
    if not ab.a_lancer(r, run_state().get('last_attempt'), maintenant):
        return False
    _etat(last_attempt=int(maintenant.timestamp()))
    try:
        lancer('scheduled', 'system', None)
    except Exception:
        pass
    return True


def scheduler():
    def boucle():
        while True:
            try:
                tick()
            except Exception:
                pass
            time.sleep(20)
    threading.Thread(target=boucle, name='kassette-appbackup', daemon=True).start()


def problem() -> dict | None:
    """Problème des alertes : dernière sauvegarde en échec."""
    last = run_state().get('last')
    if last and not last.get('ok'):
        return {'id': 'appbackup', 'level': 'error',
                'fr': f"Sauvegarde de l'application en échec : {last.get('error_fr') or last.get('error')}",
                'en': f"Application backup failed: {last.get('error')}"}
    return None


# ---------------------------------------------------------------- restauration

def _lire_etat(d: str) -> tuple[Config, Secrets]:
    api = os.path.join(d, 'api')
    try:
        cfg = Config.model_validate_json(open(os.path.join(api, 'config.json'), encoding='utf-8').read())
        p = os.path.join(api, 'secrets.json')
        sec = Secrets.model_validate_json(open(p, encoding='utf-8').read()) if os.path.exists(p) else Secrets()
    except (OSError, ValueError) as e:
        raise ab.ErreurSauvegarde('integrite', detail=f'config.json / secrets.json : {str(e)[:200]}') from None
    return cfg, sec


def migrer(cfg: Config, version: str) -> Config:
    """Migrations d'une sauvegarde d'une version antérieure : le modèle de la version installée relit la
    configuration (champs ajoutés depuis remplis par leur valeur par défaut, même format kassette-config v1)."""
    return Config.model_validate(cfg.model_dump(mode='json'))


def appliquer(d: str, manifest: dict, *, reseau: bool) -> dict:
    """Remet l'état contenu dans `d` (data/ de la sauvegarde). reseau=False : l'adresse réseau actuelle de
    l'appliance est gardée (le reste, nom d'hôte compris, vient de la sauvegarde)."""
    cfg, sec = _lire_etat(d)
    cfg = migrer(cfg, manifest.get('version', '0'))
    actuel = store.load_config()
    if not reseau:
        cfg.network = actuel.network
    api = os.path.join(d, 'api')
    tls_avant = [open(os.path.join(store.DIR, n), 'rb').read() if os.path.exists(os.path.join(store.DIR, n)) else b''
                 for n in TLS_FILES]
    with store.LOCK:
        for n in STATE_FILES[1:] + TLS_FILES:
            src, dst = os.path.join(api, n), os.path.join(store.DIR, n)
            if os.path.isfile(src):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                tmp = dst + '.tmp'
                shutil.copyfile(src, tmp)
                os.chmod(tmp, MODES.get(n, 0o600))
                os.replace(tmp, dst)
            elif n not in TLS_FILES:
                store.remove(n)
        store.save_config(cfg)
        for n in TRANSIENT:
            store.remove(n)
    rep = {'libraries': [l.name for l in cfg.libraries], 'network': reseau}
    cart = os.path.isdir(os.path.join(d, 'cartridges'))
    rep['engine'] = agent.call('appbackup_restore', dossier=d if cart else None, config=cfg.model_dump(mode='json'),
                               chap=sec.chap, timeout=3600)
    rep['system'] = agent.call('system_apply', system=cfg.system.model_dump(mode='json'),
                               network=cfg.network.model_dump(mode='json') if reseau else None, timeout=180)
    agent.call('syslog_apply', syslog=cfg.syslog.model_dump(mode='json'), timeout=90)
    agent.call('ssh_keys_apply', access=cfg.access.model_dump(mode='json'), timeout=30)
    try:
        agent.call('issue_refresh', timeout=30)
    except agent.AgentError:
        pass
    tls_apres = [open(os.path.join(store.DIR, n), 'rb').read() if os.path.exists(os.path.join(store.DIR, n)) else b''
                 for n in TLS_FILES]
    rep['tls_changed'] = tls_avant != tls_apres
    if rep['tls_changed']:
        agent.call('appbackup_restart_api', timeout=30)
    return rep


def restaurer(chemin: str, phrase: str, actor: str, ip: str | None, *, reseau: bool = False) -> dict:
    """Contrôles (appli, version, phrase, intégrité), sauvegarde automatique de l'état courant, puis restauration."""
    if not RUN_LOCK.acquire(timeout=5):      # pas de restauration pendant une sauvegarde
        raise auth.kerr(409, 'sauvegarde.en_cours')
    try:
        def avant():
            p = secrets().get('passphrase') or phrase
            i = creer(p, False)
            return {'file': i['fichier'], 'size': i['taille'],
                    'passphrase': 'scheduled' if secrets().get('passphrase') else 'restore'}
        out = {}

        def appl(d, manifest):
            out.update(appliquer(d, manifest, reseau=reseau))
        r = ab.restaurer(chemin, phrase, appli=APPLI, version_installee=__version__, appliquer=appl, avant=avant)
    finally:
        RUN_LOCK.release()
    e = r['entete']
    res = {'restored': {'file': os.path.basename(chemin), 'version': e['version'], 'created': e['created'],
                        'host': e['host']}, 'before': r['avant'], **out}
    store.audit(actor, 'appbackup.restore', {'file': os.path.basename(chemin), 'version': e['version'],
                                             'host': e['host'], 'before': (r['avant'] or {}).get('file'),
                                             'network': reseau}, ip)
    _etat(last_restore={'ts': int(time.time()), 'file': os.path.basename(chemin), 'host': e['host'],
                        'version': e['version']})
    return res


def apercu(chemin: str, phrase: str) -> dict:
    a = ab.apercu(chemin, phrase, APPLI, __version__)
    a['entete'] = dict({k: a['entete'].get(k) for k in ('app', 'version', 'created', 'host', 'sha256')},
                       fichier=os.path.basename(chemin), taille=os.path.getsize(chemin))
    return a


def recuperer(nom: str, r: dict | None = None, password: str | None = None) -> str:
    """Copie locale d'un fichier de la destination (pour restaurer) ; rend son chemin."""
    nom = ab.nom_valide(nom)
    cible = os.path.join(local_dir(), nom)
    tmp = cible + '.partiel'
    try:
        destination(r, password).recuperer(nom, tmp)
        ab.lire_entete(tmp)
        os.chmod(tmp, 0o600)
        os.replace(tmp, cible)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return cible
