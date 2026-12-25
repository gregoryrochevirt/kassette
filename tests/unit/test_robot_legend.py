"""Légende de la vue du robot : vrais codes-barres de la bibliothèque (fonction K.legendItems de robot.js, exécutée
par Node.js)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROBOT = Path(__file__).resolve().parents[2] / 'kassette' / 'api' / 'static' / 'robot.js'


def legend(lib):
    js = (f"global.window = {{}}; require({json.dumps(str(ROBOT))}); "
          f"process.stdout.write(JSON.stringify(window.K.legendItems({json.dumps(lib)})));")
    return json.loads(subprocess.run(['node', '-e', js], capture_output=True, text=True, check=True).stdout)


pytestmark = pytest.mark.skipif(not shutil.which('node'), reason='Node.js absent')


def test_vrais_prefixes():
    lib = {'generation': 'LTO8', 'cartridges': [
        {'barcode': 'VEE002L8', 'type': 'data'}, {'barcode': 'VEE001L8', 'type': 'data'},
        {'barcode': 'BAK001L8', 'type': 'data'}, {'barcode': 'ARC001LY', 'type': 'worm'},
        {'barcode': 'CLN001CU', 'type': 'clean'}]}
    items = {i['type']: i['samples'] for i in legend(lib)}
    assert items == {'data': ['BAK001L8', 'VEE001L8'], 'worm': ['ARC001LY'], 'clean': ['CLN001CU']}
    assert not any('KAS' in s for v in items.values() for s in v)


def test_types_absents_masques():
    items = legend({'generation': 'LTO9', 'cartridges': [{'barcode': 'BAR001L9', 'type': 'data'}]})
    assert [i['type'] for i in items] == ['data'] and items[0]['samples'] == ['BAR001L9']


def test_bibliotheque_vide():
    items = legend({'generation': 'LTO10', 'cartridges': []})
    assert [i['samples'] for i in items] == [['…LA'], ['…LH'], ['CLN…']]


def progress(live):
    js = (f"global.window = {{}}; require({json.dumps(str(ROBOT))}); "
          f"process.stdout.write(JSON.stringify(window.K.startProgress({json.dumps(live)})));")
    return json.loads(subprocess.run(['node', '-e', js], capture_output=True, text=True, check=True).stdout)


def test_progression_demarrage():
    u = {'vtllibrary@10.service': 'running', 'vtltape@11.service': 'start', 'vtltape@12.service': 'dead'}
    assert progress({'units': u, 'fabrics_unit': 'dead'}) == \
        {'running': 1, 'expected': 3, 'fabrics': False, 'done': 1, 'total': 4}
    tous = {k: 'running' for k in u}
    assert progress({'units': tous, 'fabrics_unit': 'start'})['done'] == 3
    assert progress({'units': tous, 'fabrics_unit': 'exited'}) is None          # prêt : vraie erreur affichée
    assert progress({'units': {k: 'dead' for k in u}, 'fabrics_unit': 'dead'}) is None   # arrêtée, rien ne démarre
