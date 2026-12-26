"""Traductions : contrôle complet de tools/i18n-check.py, et traduction française des messages de l'API."""
import subprocess
import sys
from pathlib import Path

from kassette import messages

RACINE = Path(__file__).resolve().parents[2]


def test_i18n_check():
    r = subprocess.run([sys.executable, str(RACINE / 'tools' / 'i18n-check.py')], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


def test_messages_fr():
    assert messages.to_fr('library not found') == 'bibliothèque introuvable'
    assert messages.localize({'key': 'auth.refus', 'params': {}}, 'en') == 'Invalid user name, password or code.'
    assert messages.to_fr('barcodes already used: KAS001L9, KAS002L9') == \
        'codes-barres déjà utilisés : KAS001L9, KAS002L9'
    assert messages.to_fr('invalid change: duplicate barcode: KAS001L9') == \
        'modification refusée : code-barres en double : KAS001L9'
    assert messages.to_fr('mtx -f /dev/sg3 : sortie inconnue') == 'mtx -f /dev/sg3 : sortie inconnue'


def test_localize_validation():
    d = [{'loc': ['body', 'name'], 'msg': 'String should have at least 1 character', 'type': 'string_too_short'}]
    assert messages.localize(d, 'fr')[0]['msg'] == '1 caractère(s) au moins'
    assert messages.localize(d, 'en') == d
    assert messages.lang_of({'x-kassette-lang': 'fr'}) == 'fr'
    assert messages.lang_of({'accept-language': 'fr-FR,fr;q=0.9'}) == 'fr'
    assert messages.lang_of({}) == 'en'
