#!/usr/bin/env python3
"""Génère la page Ports de kassette à partir de tools/docs/ports_data.py (source unique) :
docs/images/ports-*-{fr,en}.svg, docs/ports.md, docs/ports.en.md, docs/ports.html, et pour l'interface
kassette/api/static/ports-data.js (données lues par ports-view.js) + ports.css (feuille séparée : CSP style-src 'self').

Usage : python3 tools/docs/schema-ports.py
"""
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parents[1]
STATIC = RACINE / 'kassette' / 'api' / 'static'
sys.path.insert(0, str(ICI))
import ports_schema  # noqa: E402
from ports_data import DONNEES  # noqa: E402

if __name__ == '__main__':
    for p in ports_schema.generer(DONNEES, RACINE, ui_js=STATIC / 'ports-data.js', ui_css=STATIC / 'ports.css'):
        print(p.relative_to(RACINE))
