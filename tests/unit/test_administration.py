"""Administration commune des applis locales (docs du socle) : assistant par étapes, rôles, comptes locaux, jetons
d'API, Keycloak / Active Directory (rôles par groupes), alias /api/v1, journal d'audit enrichi, alertes, syslog,
mises à jour."""
import time

import pytest

from kassette import crypto
from kassette.model import Ad, Config, GroupRoles, Syslog

PW = 'motdepasse-long-1'


@pytest.fixture()
def api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from kassette.api import agent, auth, main, store
    monkeypatch.setattr(store, 'DIR', str(tmp_path))
    monkeypatch.setattr(main, 'refresh_console', lambda: None)
    calls = []

    def fake_call(op, timeout=300, **kw):
        calls.append((op, kw))
        if op == 'status':
            return {'units': {}, 'libraries': []}
        if op == 'ssh_keys_list':
            return []
        if op == 'system_info':
            return {'hostname': 'kassette', 'addresses': [], 'uptime': 10}
        return {'ok': True}
    monkeypatch.setattr(agent, 'call', fake_call)
    auth._FAILS.clear()
    c = TestClient(main.app, base_url='https://testserver')
    c.calls = calls
    return c


def admin(api, totp=False):
    from kassette.api import store
    cfg = Config()
    cfg.admin.password_hash, cfg.admin.totp = crypto.hash_password(PW), totp
    store.save_config(cfg)
    r = api.post('/api/v1/auth/login', json={'username': 'kassette-admin', 'password': PW})
    assert r.status_code == 200, r.text
    return r


def test_assistant_par_etapes(api):
    from kassette.api import store
    open(store.DIR + '/setup-code', 'w').write('AAAA-BBBB-CCCC-DDDD\n')
    s = api.get('/api/v1/setup/status').json()
    assert s['needs_enrollment'] and s['steps'] == ['code', 'account', 'totp', 'machine', 'access', 'backup', 'done']
    assert api.post('/api/v1/setup/start', json={'code': 'FAUX-0000-0000-0000'}).json()['key'] == 'enrol.code_faux'
    sess = api.post('/api/v1/setup/start', json={'code': 'aaaa-bbbb-cccc-dddd'}).json()['session']
    assert api.post('/api/v1/setup/account', json={'session': 'x.y', 'username': 'adm-bandes', 'password': PW,
                                                    'password2': PW, 'totp': True}).json()['key'] == 'enrol.expire'
    r = api.post('/api/v1/setup/account', json={'session': sess, 'username': 'adm-bandes', 'password': PW,
                                                 'password2': PW, 'totp': True}).json()
    assert r['qr_svg'].startswith('<?xml') or '<svg' in r['qr_svg']
    assert r['otpauth'].startswith('otpauth://totp/') and len(r['totp_secret']) >= 16
    assert api.post('/api/v1/setup/totp', json={'code': '000000' if crypto.totp_at(r['totp_secret'], int(time.time())) != '000000'
                                                 else '111111'}).json()['key'] == 'auth.totp_faux'
    ok = api.post('/api/v1/setup/totp', json={'code': crypto.totp_at(r['totp_secret'], int(time.time()))})
    assert ok.status_code == 200
    s = api.get('/api/v1/setup/status').json()
    # frise gardée telle qu'à l'enrôlement, étapes 4 à 6 à la suite
    assert s['mode'] == 'done' and s['wizard_pending'] and s['steps'][:3] == ['code', 'account', 'totp']
    me = api.get('/api/v1/me').json()
    assert me['wizard_pending'] and me['role'] == 'admin' and me['totp']
    assert api.put('/api/v1/setup/machine', json={'hostname': 'tape01', 'timezone': 'Europe/Paris',
                                                  'ntp': ['ntp.example']}).status_code == 200
    assert store.load_config().system.hostname == 'tape01'
    assert api.put('/api/v1/setup/access', json={'oidc': {'enabled': False, 'issuer': 'https://idp.example/realms/r'}}).status_code == 200
    assert api.post('/api/v1/setup/finish', json={}).json() == {'ok': True}
    assert not api.get('/api/v1/me').json()['wizard_pending']


def test_roles_comptes_locaux(api):
    admin(api)
    r = api.post('/api/v1/access/local', json={'username': 'lecteur', 'role': 'reader', 'password': PW})
    assert r.status_code == 200
    assert api.post('/api/v1/access/local', json={'username': 'lecteur', 'role': 'reader', 'password': PW}).json()['key'] == 'acces.compte_existe'
    assert api.post('/api/v1/access/local', json={'username': 'op1', 'role': 'operator', 'password': 'court'}).json()['key'] == 'compte.mdp_court'
    api.post('/api/v1/access/local', json={'username': 'op1', 'role': 'operator', 'password': PW})
    # lecteur : lecture oui, administration non
    api.cookies.clear()
    assert api.post('/api/v1/auth/login', json={'username': 'lecteur', 'password': PW}).json()['role'] == 'reader'
    assert api.get('/api/v1/audit').status_code == 200
    r = api.get('/api/v1/access')
    assert r.status_code == 403 and r.json()['key'] == 'acces.role'
    assert api.post('/api/v1/libraries', json={}).status_code == 403
    # opérateur : bibliothèques oui (validation), système non
    api.cookies.clear()
    api.post('/api/v1/auth/login', json={'username': 'op1', 'password': PW})
    assert api.post('/api/v1/libraries', json={}).status_code == 422
    assert api.put('/api/v1/system/host', json={'hostname': 'x', 'timezone': 'UTC'}).status_code == 403
    # Mon compte d'un compte supplémentaire : mot de passe propre, sessions de ce compte fermées
    r = api.post('/api/v1/me/password', json={'current': PW, 'new': PW + 'x', 'new2': PW + 'x'})
    assert r.json()['key'] == 'compte.mdp_change'
    # administrateur : le compte principal n'est pas supprimable, les autres oui (avec confirmation)
    api.cookies.clear()
    api.post('/api/v1/auth/login', json={'username': 'kassette-admin', 'password': PW})
    assert api.request('DELETE', '/api/v1/access/local/kassette-admin', json={'password': PW}).json()['key'] == 'acces.dernier_admin'
    assert api.request('DELETE', '/api/v1/access/local/lecteur', json={'password': 'faux'}).json()['key'] == 'compte.mdp_actuel'
    assert api.request('DELETE', '/api/v1/access/local/lecteur', json={'password': PW}).status_code == 200
    names = [u['username'] for u in api.get('/api/v1/access').json()['local']]
    assert names == ['kassette-admin', 'op1']


def test_jetons_api(api):
    admin(api)
    t = api.post('/api/v1/access/tokens', json={'name': 'supervision', 'role': 'reader', 'days': 30}).json()
    assert t['value'].startswith('kst_') and 'hash' not in t
    assert 'value' not in api.get('/api/v1/access/tokens').json()[0]
    api.cookies.clear()
    h = {'Authorization': 'Bearer ' + t['value']}
    assert api.get('/api/v1/audit', headers=h).status_code == 200
    assert api.put('/api/v1/settings', json={'iscsi': {}}, headers=h).status_code == 403
    assert api.get('/api/v1/audit', headers={'Authorization': 'Bearer kst_faux'}).json()['key'] == 'auth.session'
    admin(api)
    assert api.delete('/api/v1/access/tokens/' + t['id']).status_code == 200
    api.cookies.clear()
    assert api.get('/api/v1/audit', headers=h).status_code == 401


def test_roles_par_groupes():
    from kassette.api import sso
    g = GroupRoles(admin=['dl-kassette-fc'], operator=['dl-kassette-rw'], reader=['dl-kassette-ro'])
    assert sso.role_of(['/dl-kassette-ro', 'autre'], g) == 'reader'
    assert sso.role_of(['CN=dl-kassette-rw,OU=Groupes,DC=example,DC=lan'], g) == 'operator'
    assert sso.role_of(['DL-KASSETTE-FC', 'dl-kassette-ro'], g) == 'admin'
    assert sso.role_of(['sans-rapport'], g) is None
    with pytest.raises(Exception):
        Ad(servers=['ldap://dc01.example.lan'])     # LDAPS seulement


def test_ad_connexion_et_reauth(api, monkeypatch):
    from kassette.api import sso, store
    admin(api)
    assert api.put('/api/v1/access/ad', json={'enabled': True, 'servers': ['ldaps://dc01.example.lan:636'],
                                              'base_dn': 'DC=example,DC=lan', 'bind_dn': 'CN=svc,DC=example,DC=lan',
                                              'password': 'liaison', 'groups': {'operator': ['dl-kassette-rw']}}).status_code == 200
    assert store.load_secrets().ad_password == 'liaison'
    assert api.get('/api/v1/access').json()['ad']['password_set'] is True
    seen = {}

    def fake_auth(a, bind, user, pw):
        seen['bind'] = bind
        if pw != 'mdp-ad':
            from kassette.api import auth
            raise auth.kerr(401, 'auth.refus')
        return 'CN=jean,DC=example,DC=lan', ['CN=dl-kassette-rw,OU=G,DC=example,DC=lan']
    monkeypatch.setattr(sso, 'ad_authenticate', fake_auth)
    api.cookies.clear()
    assert api.post('/api/v1/auth/login', json={'username': 'jean', 'password': 'faux'}).json()['key'] == 'auth.refus'
    r = api.post('/api/v1/auth/login', json={'username': 'jean', 'password': 'mdp-ad'}).json()
    assert r == {'user': 'jean', 'role': 'operator', 'method': 'ad'} and seen['bind'] == 'liaison'
    me = api.get('/api/v1/me').json()
    assert me['method'] == 'ad' and not me['local']
    assert api.post('/api/v1/me/password', json={'current': 'a', 'new': 'b', 'new2': 'b'}).json()['key'] == 'acces.pas_local'
    entries = api.get('/api/v1/audit').json()['entries']
    assert entries[0]['method'] == 'ad' and entries[0]['action'] == 'auth.login'
    assert any(e['action'] == 'auth.refus' and e['result'] == 'failure' for e in entries)


def test_oidc_session_reauth():
    from kassette.api import auth
    u = auth.User('alice', 'admin', 'oidc', int(time.time()))
    auth.require_reauth(None, None, None, u)
    old = auth.User('alice', 'admin', 'oidc', int(time.time()) - 3600)
    with pytest.raises(Exception) as e:
        auth.require_reauth(None, None, None, old)
    assert e.value.detail['key'] == 'auth.reauth'


def test_alias_v1_et_chemins_anciens(api):
    admin(api)
    assert api.get('/api/me').json()['user'] == api.get('/api/v1/me').json()['user'] == 'kassette-admin'
    assert api.get('/api/v1/config/schema').json()['title'] == 'kassette-config'
    assert api.get('/api/v1/auth/methods').json() == {'local': True, 'oidc': False, 'ad': False}


def test_alertes_syslog_majs(api, tmp_path):
    from kassette.agent import admin as agent_admin
    from kassette.api import updates
    admin(api)
    r = api.put('/api/v1/alerts', json={'enabled': True, 'recipients': ['ops@example.com'],
                                        'smtp': {'provider': 'gmail', 'host': 'smtp.gmail.com', 'port': 587,
                                                 'security': 'starttls', 'auth': 'password', 'username': 'a@example.com'}})
    assert r.status_code == 200
    assert api.put('/api/v1/alerts', json={'recipients': ['pas-une-adresse']}).status_code == 422
    a = api.get('/api/v1/alerts').json()
    assert a['settings']['smtp']['host'] == 'smtp.gmail.com' and a['password_set'] is False
    assert isinstance(a['problems'], list)
    # syslog : appliqué par le moteur root, configuration rsyslog RFC 5424
    r = api.put('/api/v1/logs/syslog', json={'enabled': True, 'host': 'syslog.example.com', 'port': 6514, 'protocol': 'tls'})
    assert r.status_code == 200 and api.calls[-1][0] == 'syslog_apply'
    conf = agent_admin.syslog_conf(Syslog(enabled=True, host='syslog.example.com', port=6514, protocol='tls'))
    assert 'RSYSLOG_SyslogProtocol23Format' in conf and 'StreamDriverMode="1"' in conf and 'imjournal' not in conf
    # mises à jour : comparaison de versions, empreinte, fichier déposé contrôlé
    assert updates.vt('0.10.0') > updates.vt('0.9.3') and updates.vt('v0.2.0') == updates.vt('0.2.0')
    assert updates._sha_from('a' * 64 + '  kassette_0.3.0_all.deb\n', 'kassette_0.3.0_all.deb') == 'a' * 64
    r = api.post('/api/v1/updates/upload?name=autre.deb', content=b'!<arch>\nxx')
    assert r.json()['key'] == 'maj.fichier'
    r = api.post('/api/v1/updates/upload?name=kassette_0.3.0_all.deb', content=b'!<arch>\nxx')
    assert r.status_code == 200 and r.json()['version'] == '0.3.0'
    assert api.put('/api/v1/updates/source', json={'source': 'http', 'url': 'https://maj.example/latest.json'}).status_code == 200
