"""Accès administrateur (règle commune des appliances) : propriétés OVF, premier accès avec ou sans double
authentification, QR code, ré-authentification, profil, messages communs, bannière de la console."""
import re
import time

import pytest

from kassette import cli, crypto, messages
from kassette.model import USER_RE, Config


@pytest.fixture()
def api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from kassette.api import auth, main, store
    monkeypatch.setattr(store, 'DIR', str(tmp_path))
    monkeypatch.setattr(main, 'refresh_console', lambda: None)
    auth._FAILS.clear()
    c = TestClient(main.app, base_url='https://testserver')
    c.state = tmp_path
    return c


def code_now(secret):
    return crypto.totp_at(secret, int(time.time()))


def test_identifiant_regle_commune():
    for ok in ('kassette-admin', 'abc', 'a_b-c1', 'a' * 32):
        assert re.fullmatch(USER_RE, ok)
    for ko in ('ab', 'a.b', 'Admin', '1abc', 'a' * 33, 'é-admin'):
        assert not re.fullmatch(USER_RE, ko)


def test_proprietes_ovf_communes():
    cfg, admin = cli.config_ovf({'hostname': 'Tape01.Lab.Example', 'ntp': 'ntp1.example, ntp2.example',
                                 'ip': '192.0.2.20/24', 'gateway': '192.0.2.254', 'dns': '192.0.2.1,192.0.2.2',
                                 'domain': '', 'admin_user': 'adm-bandes', 'admin_password': 'motdepasse-long-1',
                                 'admin_totp': 'False'})
    assert cfg.system.hostname == 'tape01' and cfg.network.search == ['lab.example']
    assert cfg.system.ntp == ['ntp1.example', 'ntp2.example']
    assert cfg.network.mode == 'static' and cfg.network.address == '192.0.2.20/24' and cfg.network.dns == ['192.0.2.1', '192.0.2.2']
    assert cfg.admin.username == 'adm-bandes' and cfg.admin.totp is False
    assert crypto.check_password('motdepasse-long-1', cfg.admin.password_hash)
    assert admin['refused'] is None and admin['password'] == 'motdepasse-long-1'
    # booléen coché par le client vSphere
    cfg, _ = cli.config_ovf({'admin_password': 'motdepasse-long-1', 'admin_totp': 'True'})
    assert cfg.admin.totp is True and cfg.admin.username == 'kassette-admin' and cfg.network.mode == 'dhcp'


def test_proprietes_ovf_refusees():
    cfg, admin = cli.config_ovf({'admin_password': 'court'})
    assert admin['refused'] == 'compte.mdp_court' and cfg.admin.password_hash is None
    cfg, admin = cli.config_ovf({'admin_user': 'a.b', 'admin_password': 'motdepasse-long-1'})
    assert admin['refused'] == 'compte.identifiant' and cfg.admin.password_hash is None
    cfg, admin = cli.config_ovf({})
    assert admin['refused'] is None and cfg.admin.password_hash is None


def test_banniere_console():
    fp = 'AA:BB:CC'
    t = cli.issue_text('0.2.0', fp, 'kassette-admin', 'code', 'ABCD-EF01-2345-6789')
    assert 'kassette 0.2.0' in t and 'https://\\4/' in t and fp in t
    assert 'Compte administrateur / administrator account : kassette-admin' in t
    assert "Code d'enrôlement / enrolment code : ABCD-EF01-2345-6789" in t
    assert '« sudo kassette-ctl reset-admin »' in t and 'kassette-ops' in t
    t = cli.issue_text('0.2.0', fp, 'kassette-admin', 'done', None)
    assert 'enrolment code' not in t
    t = cli.issue_text('0.2.0', fp, 'kassette-admin', 'code', 'ABCD-EF01-2345-6789', 'compte.mdp_court')
    assert "Mot de passe de l'OVF refusé (Mot de passe : 12 caractères minimum)" in t
    assert 'OVF password rejected (Password: at least 12 characters)' in t


def test_code_enrolement_format(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, 'STATE', str(tmp_path))
    monkeypatch.setattr(cli.shutil, 'chown', lambda *a, **k: None)
    c = cli.new_code()
    assert re.fullmatch(r'[0-9A-F]{4}(-[0-9A-F]{4}){3}', c)
    assert (tmp_path / 'setup-code').read_text().strip() == c


def test_enrolement_sans_totp(api):
    (api.state / 'setup-code').write_text('ABCD-EF01-2345-6789\n')
    r = api.get('/api/setup')
    assert r.json()['mode'] == 'code' and r.json()['username'] == 'kassette-admin'
    r = api.post('/api/setup/start', json={'code': 'FFFF-FFFF-FFFF-FFFF', 'username': 'kassette-admin',
                                           'password': 'motdepasse-long-1'})
    assert r.status_code == 401 and r.json()['key'] == 'enrol.code_faux'
    r = api.post('/api/setup/start', json={'code': 'abcd-ef01-2345-6789', 'username': 'a.b',
                                           'password': 'motdepasse-long-1'})
    assert r.status_code == 422 and r.json()['key'] == 'compte.identifiant'
    r = api.post('/api/setup/start', json={'code': 'abcd-ef01-2345-6789', 'username': 'adm-bandes',
                                           'password': 'motdepasse-long-1', 'password2': 'autre-mot-de-passe',
                                           'totp_enabled': False})
    assert r.json()['key'] == 'compte.mdp_differents'
    r = api.post('/api/setup/start', json={'code': 'abcd-ef01-2345-6789', 'username': 'adm-bandes',
                                           'password': 'motdepasse-long-1', 'password2': 'motdepasse-long-1',
                                           'totp_enabled': False})
    assert r.status_code == 200 and r.json()['done'] is True
    assert not (api.state / 'setup-code').exists()
    me = api.get('/api/me').json()
    assert me['user'] == 'adm-bandes' and me['totp'] is False
    api.cookies.clear()
    assert api.get('/api/setup').json()['totp'] is False
    r = api.post('/api/login', json={'username': 'adm-bandes', 'password': 'motdepasse-long-1'})
    assert r.status_code == 200
    # ré-authentification d'une action sensible : mot de passe du compte
    from kassette.api import auth
    auth.require_reauth(None, 'motdepasse-long-1')
    with pytest.raises(Exception):
        auth.require_reauth('123456', 'mauvais')


def test_enrolement_avec_totp_et_qr(api):
    (api.state / 'setup-code').write_text('ABCD-EF01-2345-6789\n')
    r = api.post('/api/setup/start', json={'code': 'ABCD-EF01-2345-6789', 'username': 'kassette-admin',
                                           'password': 'motdepasse-long-1', 'totp_enabled': True})
    d = r.json()
    assert d['done'] is False and d['qr'].lstrip().startswith('<') and '<svg' in d['qr']
    assert d['uri'].startswith('otpauth://totp/kassette%20%28') and 'issuer=kassette' in d['uri']
    r = api.post('/api/setup/finish', json={'totp': '000000' if code_now(d['secret']) != '000000' else '111111'})
    assert r.status_code == 401 and r.json()['key'] == 'auth.totp_faux'
    r = api.post('/api/setup/finish', json={'totp': code_now(d['secret'])})
    assert r.status_code == 200 and api.get('/api/me').json()['totp'] is True
    api.cookies.clear()
    r = api.post('/api/login', json={'username': 'kassette-admin', 'password': 'motdepasse-long-1'})
    assert r.status_code == 401 and r.json()['key'] == 'auth.totp_requis'
    r = api.post('/api/login', json={'username': 'kassette-admin', 'password': 'motdepasse-long-1',
                                     'totp': code_now(d['secret'])})
    assert r.status_code == 200


def test_compte_ovf_avec_totp(api):
    from kassette.api import store
    cfg, _ = cli.config_ovf({'admin_password': 'motdepasse-long-1', 'admin_totp': 'true'})
    store.save_config(cfg)
    s = api.get('/api/setup').json()
    assert s['mode'] == 'password' and s['totp'] is True
    r = api.post('/api/login', json={'username': 'kassette-admin', 'password': 'motdepasse-long-1', 'totp': '123456'})
    assert r.status_code == 401         # compte pas encore utilisable : TOTP à activer d'abord
    r = api.post('/api/setup/start', json={'username': 'kassette-admin', 'password': 'mauvais'})
    assert r.json()['key'] == 'auth.refus'
    d = api.post('/api/setup/start', json={'username': 'kassette-admin', 'password': 'motdepasse-long-1'}).json()
    assert '<svg' in d['qr']
    assert api.post('/api/setup/finish', json={'totp': code_now(d['secret'])}).status_code == 200
    assert api.get('/api/setup').json()['mode'] == 'done'


def test_compte_ovf_sans_totp_et_profil(api):
    from kassette.api import auth, store
    cfg, _ = cli.config_ovf({'admin_password': 'motdepasse-long-1'})
    store.save_config(cfg)
    auth.set_state(ovf_password=True)
    assert api.get('/api/setup').json()['mode'] == 'done'
    assert api.post('/api/login', json={'username': 'kassette-admin', 'password': 'motdepasse-long-1'}).status_code == 200
    assert api.get('/api/me').json()['ovf_password'] is True
    r = api.post('/api/account/password', json={'current': 'faux-mot-de-passe', 'new': 'nouveau-mot-de-passe',
                                                'new2': 'nouveau-mot-de-passe'})
    assert r.json()['key'] == 'compte.mdp_actuel'
    r = api.post('/api/account/password', json={'current': 'motdepasse-long-1', 'new': 'nouveau-mot-de-passe',
                                                'new2': 'nouveau-mot-de-passe'})
    assert r.json()['key'] == 'compte.mdp_change' and api.get('/api/me').json()['ovf_password'] is False
    # activation depuis le profil, puis désactivation avec un code valide
    d = api.post('/api/account/totp/start', json={'password': 'nouveau-mot-de-passe'}).json()
    assert '<svg' in d['qr']
    r = api.post('/api/account/totp/finish', json={'totp': code_now(d['secret'])})
    assert r.json()['key'] == 'totp.active' and api.get('/api/me').json()['totp'] is True
    r = api.post('/api/account/totp/disable', json={'totp': code_now(d['secret'])})
    assert r.json()['key'] == 'totp.desactive' and api.get('/api/me').json()['totp'] is False


def test_trop_d_echecs_et_langue(api):
    from kassette.api import store
    cfg, _ = cli.config_ovf({'admin_password': 'motdepasse-long-1'})
    store.save_config(cfg)
    for _ in range(5):
        r = api.post('/api/login', json={'username': 'kassette-admin', 'password': 'mauvais'},
                     headers={'X-Kassette-Lang': 'en'})
        assert r.status_code == 401 and r.json()['detail'] == 'Invalid user name, password or code.'
    r = api.post('/api/login', json={'username': 'kassette-admin', 'password': 'motdepasse-long-1'},
                 headers={'X-Kassette-Lang': 'fr'})
    assert r.status_code == 429 and r.json()['key'] == 'auth.trop_essais'
    assert r.json()['detail'] == messages.MSG['auth.trop_essais'][0]


def test_session_expiree(api):
    r = api.get('/api/me')
    assert r.status_code == 401 and r.json()['key'] == 'auth.session'


def test_messages_communs_complets():
    for k, (fr, en) in messages.MSG.items():
        assert fr and en and fr != en
    assert messages.text('console.reset', 'en', code='X') == 'Administrator account reset; new enrolment code: X'
    assert isinstance(Config().admin.totp, bool)


def test_environnement_ovf_decode():
    env = ('<Environment><PropertySection>'
           '<Property oe:key="kassette.admin_password" oe:value="a&amp;b&lt;c&quot;d-123456"/>'
           '<Property oe:key="kassette.admin_totp" oe:value="True"/></PropertySection></Environment>')
    p = cli.ovf_properties(env)
    assert p['kassette.admin_password'] == 'a&b<c"d-123456' and cli.vrai(p['kassette.admin_totp'])
