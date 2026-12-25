import pytest
import yaml

from kassette import configfile, crypto
from kassette.model import Cartridge, Config, Initiator, Library, Secrets

PASS = 'phrase-de-passe-de-test'


def sample():
    lib = Library(id=10, name='lib1', generation='LTO9', drives=2, slots=24, capacity_mb=1024, serial='KSABCD1',
                  cartridges=[Cartridge(barcode=f'KAS00{i}L9', slot=i + 1) for i in range(5)],
                  initiators=[Initiator(iqn='iqn.1993-08.org.debian:01:abc', chap_user='bareos')])
    c = Config(libraries=[lib])
    c.admin.password_hash = crypto.hash_password('motdepasse-de-test', salt=b'0123456789abcdef')
    s = Secrets(admin_totp=crypto.totp_new(), chap={'10/iqn.1993-08.org.debian:01:abc': crypto.chap_secret()})
    return c, s


def test_roundtrip_yaml_with_secrets():
    c, s = sample()
    txt = configfile.export(c, s, PASS, 'kassette-test')
    assert s.chap['10/iqn.1993-08.org.debian:01:abc'] not in txt and s.admin_totp not in txt
    c2, s2 = configfile.parse(txt, PASS)
    assert c2.libraries == c.libraries and c2.admin == c.admin
    assert s2 == s


def test_roundtrip_json_without_secrets():
    c, s = sample()
    txt = configfile.export(c, s, None, 'h', 'json')
    c2, s2 = configfile.parse(txt)
    assert c2.libraries == c.libraries and s2 == Secrets()
    assert 'secrets' not in txt


def test_wrong_passphrase():
    c, s = sample()
    txt = configfile.export(c, s, PASS, 'h')
    with pytest.raises(configfile.ConfigFileError, match='wrong passphrase'):
        configfile.parse(txt, 'mauvaise-phrase-de-passe')
    with pytest.raises(configfile.ConfigFileError, match='passphrase required'):
        configfile.parse(txt, None)


def test_bad_format_and_unknown_field():
    with pytest.raises(configfile.ConfigFileError):
        configfile.parse('format: autre\nversion: 1\n')
    with pytest.raises(configfile.ConfigFileError):
        configfile.parse('format: kassette-config\nversion: 1\ninconnu: 1\n')


def test_example_file_is_valid():
    import os
    p = os.path.join(os.path.dirname(__file__), '..', '..', 'docs', 'exemples', 'kassette-config-exemple.yaml')
    cfg, sec = configfile.parse(open(p).read(), 'exemple-phrase-de-passe')
    assert cfg.libraries and cfg.system.hostname
    assert sec.chap


def test_diff_and_merge():
    c, s = sample()
    n = c.model_copy(deep=True)
    n.libraries[0].drives = 4
    n.libraries[0].cartridges.append(Cartridge(barcode='KAS009L9', slot=10))
    n.system.hostname = 'autre'
    d = configfile.diff(c, n)
    assert d['system']['changed'] and d['libraries']['changed'] and not d['iscsi']['changed']
    det = d['libraries_detail'][0]
    assert det['shape'] == ['drives'] and det['cartridges_added'] == ['KAS009L9']
    m = configfile.merge(c, n, ['libraries'])
    assert m.libraries[0].drives == 4 and m.system.hostname == c.system.hostname


def test_vector_is_stable():
    """Vecteur fixe : sel et nonce imposés → chiffré reproductible (contrôle de compatibilité des versions)."""
    s = Secrets(admin_totp='JBSWY3DPEHPK3PXP')
    e = crypto.encrypt_secrets(s, PASS, salt=b'\0' * 16, nonce=b'\1' * 12)
    assert crypto.decrypt_secrets(e, PASS) == s
    assert e.ct == crypto.encrypt_secrets(s, PASS, salt=b'\0' * 16, nonce=b'\1' * 12).ct
