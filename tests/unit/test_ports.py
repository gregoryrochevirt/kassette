"""Ports : la documentation (kassette/ports.py) suit le pare-feu livré et le code ; fichiers générés à jour."""
import re
import subprocess
import sys
from pathlib import Path

from kassette import ports

RACINE = Path(__file__).resolve().parents[2]


def test_ports_entrants_egaux_au_pare_feu():
    nft = (RACINE / 'packaging' / 'debian' / 'kassette.nft').read_text()
    ouverts = {int(p) for p in re.search(r'tcp dport \{([^}]*)\}', nft).group(1).replace(' ', '').split(',')}
    assert ouverts == ports.inbound_tcp() == {22, 443, 3260}
    assert 'udp sport 67 udp dport 68 accept' in nft and any(f['id'] == 'dhcp' for f in ports.FLOWS)
    assert 'udp sport 547 udp dport 546 accept' in nft and any(f['id'] == 'dhcpv6' for f in ports.FLOWS)


def test_port_par_defaut_de_l_interface():
    src = (RACINE / 'kassette' / 'api' / 'main.py').read_text()
    assert "os.environ.get('KASSETTE_PORT', '443')" in src


def test_fichiers_generes_a_jour():
    gen = [RACINE / 'docs' / 'ports.md', RACINE / 'docs' / 'kassette-ports.html',
           RACINE / 'kassette' / 'api' / 'static' / 'ports-schemas.js']
    avant = [p.read_bytes() for p in gen]
    subprocess.run([sys.executable, str(RACINE / 'tools' / 'docs' / 'ports.py')], check=True, capture_output=True)
    assert [p.read_bytes() for p in gen] == avant, 'lancer tools/docs/ports.py'


def test_chaque_flux_complet():
    for f in ports.FLOWS:
        assert f['proto'] in ('TCP', 'UDP', 'UDP+TCP')
        for k in ('src', 'dst', 'service', 'change'):
            assert len(f[k]) == 2 and all(x.strip() for x in f[k])
