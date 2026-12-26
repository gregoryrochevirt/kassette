"""Ports : la source unique (tools/docs/ports_data.py) suit le pare-feu livré et le code ; fichiers générés à jour
(contrôles du rendu : tools/docs/test_ports_schemas.py, composant commun)."""
import re
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE / 'tools' / 'docs'))
from ports_data import DONNEES  # noqa: E402

FLOWS = {f['id']: f for f in DONNEES['flows']}
ENTRANTS = ('https', 'iscsi', 'ssh')   # seuls flux vers l'appliance


def test_ports_entrants_egaux_au_pare_feu():
    nft = (RACINE / 'packaging' / 'debian' / 'kassette.nft').read_text()
    ouverts = {int(p) for p in re.search(r'tcp dport \{([^}]*)\}', nft).group(1).replace(' ', '').split(',')}
    assert ouverts == {int(FLOWS[i]['port']) for i in ENTRANTS} == {22, 443, 3260}
    assert all(FLOWS[i]['proto'] == 'TCP' for i in ENTRANTS)
    assert 'udp sport 67 udp dport 68 accept' in nft and FLOWS['dhcp']['port'] == '68 → 67'
    assert 'udp sport 547 udp dport 546 accept' in nft and FLOWS['dhcpv6']['port'] == '546 → 547'


def test_port_par_defaut_de_l_interface():
    src = (RACINE / 'kassette' / 'api' / 'main.py').read_text()
    assert "os.environ.get('KASSETTE_PORT', '443')" in src


def test_fichiers_generes_a_jour():
    st = RACINE / 'kassette' / 'api' / 'static'
    gen = [RACINE / 'docs' / 'ports.md', RACINE / 'docs' / 'ports.en.md', RACINE / 'docs' / 'ports.html',
           st / 'ports-data.js', st / 'ports.css'] + sorted((RACINE / 'docs' / 'images').glob('ports-*.svg'))
    avant = [p.read_bytes() for p in gen]
    subprocess.run([sys.executable, str(RACINE / 'tools' / 'docs' / 'schema-ports.py')], check=True, capture_output=True)
    assert [p.read_bytes() for p in gen] == avant, 'lancer tools/docs/schema-ports.py'


def test_interface_charge_la_section_commune():
    html = (RACINE / 'kassette' / 'api' / 'static' / 'index.html').read_text()
    for f in ('ports.css', 'ports-data.js', 'ports-view.js'):
        assert f'/static/{f}' in html
    assert '<style' not in (RACINE / 'kassette' / 'api' / 'static' / 'ports-data.js').read_text()


def test_chaque_flux_complet():
    for f in DONNEES['flows']:
        assert f['proto'] in ('TCP', 'UDP', 'UDP+TCP')
        for k in ('src', 'dst'):
            v = f[k]
            assert (isinstance(v, str) and v.strip()) or (set(v) == {'fr', 'en'} and all(x.strip() for x in v.values()))
