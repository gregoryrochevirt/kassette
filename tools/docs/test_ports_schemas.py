"""Section Ports v2 (composant Ports commun) : schémas docs/images/ports-*.svg, docs/ports*.md,
docs/ports.html générés par tools/docs/schema-ports.py. Fichier identique dans chaque dépôt (sync.sh).

- les fichiers sont à jour (régénération identique) ;
- chaque lien (classe « l », hors légende) part du bord de sa boîte data-de et arrive sur le bord de sa boîte
  data-vers, avec une pointe ; TCP et UDP sont deux classes distinctes ;
- chaque étiquette de lien donne port/TCP|UDP (ou le protocole « autre ») ;
- aucune police sous 12 px ;
- chaque texte tient dans la boîte qui le contient, en français et en anglais (mesure réelle par Chromium via
  Playwright ; test sauté si Playwright est absent ; PLAYWRIGHT_CHROMIUM=<chemin> pour un Chromium déjà installé) ;
- tableau à 3 colonnes (Source → Destination | Port | Protocole), aucune commande d'ouverture de ports ;
- les copies du composant commun sont présentes (ports_schema.py, ports_logos.py, ports-view.js).

Lancer : python3 -m pytest tools/docs/test_ports_schemas.py
"""
import importlib.util
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ICI = Path(__file__).resolve().parent
RACINE = ICI.parents[1]
NS = '{http://www.w3.org/2000/svg}'
TOL = 1.5
sys.path.insert(0, str(ICI))
import ports_schema as ps  # noqa: E402
from ports_data import DONNEES  # noqa: E402


def charger_generateur():
    spec = importlib.util.spec_from_file_location('schema_ports', ICI / 'schema-ports.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def fichiers():
    return sorted((RACINE / 'docs' / 'images').glob('ports-*.svg'))


def boite(e):
    x, y = float(e.get('x', 0)), float(e.get('y', 0))
    return x, y, x + float(e.get('width')), y + float(e.get('height'))


def sur_bord(p, r):
    x, y = p
    x0, y0, x1, y1 = r
    dedans = x0 - TOL <= x <= x1 + TOL and y0 - TOL <= y <= y1 + TOL
    return dedans and (min(abs(x - x0), abs(x - x1)) <= TOL or min(abs(y - y0), abs(y - y1)) <= TOL)


def extremites(d):
    m = re.fullmatch(r'M(-?[\d.]+) (-?[\d.]+)H(-?[\d.]+)', d)
    assert m, d
    return (float(m[1]), float(m[2])), (float(m[3]), float(m[2]))


def test_fichiers_a_jour():
    """Chaque déploiement a son SVG FR et EN, identiques à une régénération."""
    attendus = {f'ports-{dep["id"]}-{lang}.svg' for dep in DONNEES['deployments'] for lang in ps.LANGS}
    assert {p.name for p in fichiers()} == attendus
    for dep in DONNEES['deployments']:
        for lang in ps.LANGS:
            p = RACINE / 'docs' / 'images' / f'ports-{dep["id"]}-{lang}.svg'
            assert p.read_text(encoding='utf-8') == ps.Schema(dep, lang, DONNEES).svg(autonome=True) + '\n', \
                f'{p.name} périmé : relancer python3 tools/docs/schema-ports.py'
    for nom, lang in (('ports.md', 'fr'), ('ports.en.md', 'en')):
        assert (RACINE / 'docs' / nom).read_text(encoding='utf-8') == ps.md(DONNEES, lang), f'{nom} périmé'
    assert (RACINE / 'docs' / 'ports.html').read_text(encoding='utf-8') == ps.page_html(DONNEES), 'ports.html périmé'


def test_flux_complets():
    """Chaque flux du tableau a source, destination, port, protocole, obligatoire/optionnel ; chaque lien dessiné
    renvoie à un flux du tableau et chaque flux figure sur au moins un schéma (sauf hors_schema)."""
    ps.verifier(DONNEES)
    dessines = {li['flow'] for dep in DONNEES['deployments'] for li in dep['links']}
    for f in DONNEES['flows']:
        for k in ('src', 'dst', 'port', 'proto', 'required'):
            assert k in f, (f['id'], k)
        assert f['id'] in dessines or f.get('hors_schema'), f"flux {f['id']} absent des schémas"


@pytest.mark.parametrize('chemin', fichiers(), ids=lambda p: p.name)
def test_liens_relies(chemin):
    s = ET.fromstring(chemin.read_text(encoding='utf-8'))
    boites = {e.get('data-boite'): boite(e) for e in s.iter(NS + 'rect') if e.get('data-boite')}
    liens = [e for e in s.iter(NS + 'path') if 'l' in (e.get('class') or '').split()
             and 'legende' not in (e.get('class') or '').split()]
    assert liens, 'aucun lien'
    for e in liens:
        a, b = extremites(e.get('d'))
        de, vers = e.get('data-de'), e.get('data-vers')
        assert de in boites and vers in boites, (de, vers)
        assert sur_bord(a, boites[de]), f'{de}→{vers} : départ {a} hors du bord de « {de} »'
        assert sur_bord(b, boites[vers]), f'{de}→{vers} : arrivée {b} hors du bord de « {vers} »'
        cls = set(e.get('class').split())
        assert len(cls & {'l-tcp', 'l-udp', 'l-autre'}) == 1, cls
        assert (e.get('marker-end') or '').startswith('url(#ps-'), 'lien sans pointe'


@pytest.mark.parametrize('chemin', fichiers(), ids=lambda p: p.name)
def test_etiquettes_et_polices(chemin):
    texte = chemin.read_text(encoding='utf-8')
    for t in re.findall(r'font-size:([\d.]+)px', texte):
        assert float(t) >= 12, f'police {t} px < 12 px'
    s = ET.fromstring(texte)
    pills = [e for e in s.iter(NS + 'text') if 'ps-p' in (e.get('class') or '')]
    liens = [e for e in s.iter(NS + 'path') if 'l' in (e.get('class') or '').split()
             and 'legende' not in (e.get('class') or '').split()]
    assert len(pills) == len(liens)
    for e in pills:
        assert re.match(r'^(\d[\d\-, ]*/(TCP|UDP)|\S)', e.text), e.text
    for e in liens:
        cls = e.get('class')
        if 'l-tcp' in cls or 'l-udp' in cls:
            assert any(('/TCP' if 'l-tcp' in cls else '/UDP') in (p.text or '') for p in pills)


MESURE_JS = """() => {
  const svg = document.querySelector('svg');
  const cadres = [...svg.querySelectorAll('rect')].filter((e) => !e.classList.contains('ps-fond') && !e.classList.contains('ic-d'))
    .map((e) => ({ x: +e.getAttribute('x'), y: +e.getAttribute('y'), w: +e.getAttribute('width'), h: +e.getAttribute('height') }));
  const out = [];
  for (const t of svg.querySelectorAll('text')) {
    const b = t.getBBox(), ax = b.x + b.width / 2, ay = b.y + b.height / 2;
    const c = cadres.filter((r) => ax >= r.x && ax <= r.x + r.w && ay >= r.y && ay <= r.y + r.h).sort((a, z) => a.w * a.h - z.w * z.h)[0];
    out.push({ texte: t.textContent, b: [b.x, b.y, b.x + b.width, b.y + b.height], r: c ? [c.x, c.y, c.x + c.w, c.y + c.h] : null,
               W: +svg.getAttribute('width') });
  }
  return out;
}"""


@pytest.mark.parametrize('chemin', fichiers(), ids=lambda p: p.name)
def test_textes_dans_leur_boite(chemin):
    sync_playwright = pytest.importorskip('playwright.sync_api').sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get('PLAYWRIGHT_CHROMIUM') or None)
        pg = b.new_page(viewport={'width': 1800, 'height': 1200})
        pg.goto(chemin.as_uri())
        mesures = pg.evaluate(MESURE_JS)
        b.close()
    defauts = []
    for m in mesures:
        x0, y0, x1, y1 = m['b']
        if m['r'] is None:   # titre et sous-titre : dans le cadre du dessin
            if x0 < 0 or x1 > m['W']:
                defauts.append(f"« {m['texte']} » sort du dessin")
            continue
        r = m['r']
        if x0 < r[0] + 3 or x1 > r[2] - 3 or y0 < r[1] + 1 or y1 > r[3] - 1:
            defauts.append(f"« {m['texte']} » {[round(v) for v in m['b']]} déborde de {[round(v) for v in r]}")
    assert not defauts, '\n'.join(defauts)


PARE_FEU = re.compile(r'\b(ufw|firewall-cmd|netsh|New-NetFirewallRule|iptables|ip6tables|nft add|nft insert)\b')


def test_tableau_trois_colonnes_sans_commandes():
    for nom in ('ports.md', 'ports.en.md'):
        t = (RACINE / 'docs' / nom).read_text(encoding='utf-8')
        assert '|---|---|---|\n' in t and '|---|---|---|---|' not in t, f'{nom} : tableau à 3 colonnes attendu'
        assert not PARE_FEU.search(t), f'{nom} : commande de pare-feu ({PARE_FEU.search(t)[0]})'
    assert not PARE_FEU.search((RACINE / 'docs' / 'ports.html').read_text(encoding='utf-8'))
    assert 'firewall' not in DONNEES, 'plus de commandes de pare-feu dans ports_data.py'


def test_css_externe_sans_style_en_ligne():
    """Mode CSP stricte (style-src 'self') : données sans CSS ni <style>, feuille séparée complète."""
    m = ps.module_ui(DONNEES, css_externe=True)
    assert 'css' not in m
    for lang in ps.LANGS:
        for s in m[lang]['schemas']:
            assert '<style' not in s['svg'] and 'style=' not in s['svg'], s['id']
    css = ps.css_ui(DONNEES)
    for sel in ('.psv{', '.psv .psv-tab', '.psv .ps-svg .l-tcp', '.psv .ps-svg .ps-n'):
        assert sel in css, sel
    assert '<' not in css


def test_composant_commun_present():
    assert ps.VERSION == 2
    for f in ('ports_schema.py', 'ports_logos.py', 'ports-view.js'):
        assert (ICI / f).is_file(), f'{f} absent : recopier le composant Ports commun'
