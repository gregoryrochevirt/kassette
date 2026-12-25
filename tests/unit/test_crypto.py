from kassette import crypto


def test_password():
    h = crypto.hash_password('motdepasse-solide')
    assert crypto.check_password('motdepasse-solide', h)
    assert not crypto.check_password('autre', h)
    assert not crypto.check_password('x', None)


def test_totp_rfc6238_vector():
    # RFC 6238, annexe B (SHA-1, clé « 12345678901234567890 »), 8 chiffres 94287082 → 6 derniers 287082
    import base64
    sec = base64.b32encode(b'12345678901234567890').decode()
    assert crypto.totp_at(sec, 59) == '287082'
    assert crypto.totp_check(sec, '287082', now=59)
    assert not crypto.totp_check(sec, '000000', now=59)


def test_chap_secret_length():
    s = crypto.chap_secret()
    assert len(s) == 16
