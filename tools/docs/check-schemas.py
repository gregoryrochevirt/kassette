#!/usr/bin/env python3
"""Contrôle des schémas générés (docs/kassette-schemas.html ; la page Ports, docs/ports.html, est contrôlée par
tools/docs/test_ports_schemas.py), rendus dans un vrai navigateur, en français et en
anglais, clair et sombre :

- chaque texte tient dans la plus petite boîte (rect) qui contient son point d'ancrage ;
- chaque lien (ligne + pointe de flèche) est relié aux deux bouts : départ et pointe sur le bord d'une boîte ;
- aucun texte vide de traduction (data-fr et data-en non vides).

Usage : python3 tools/docs/check-schemas.py      (code retour 1 s'il reste un défaut)
Navigateur : Playwright (Chromium), comme tools/ui.py.
"""
from __future__ import annotations

import os
import sys

from playwright.sync_api import sync_playwright

RACINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PAGES = ['file://' + os.path.join(RACINE, 'docs', n) for n in ('kassette-schemas.html',)]

JS = r"""
() => {
  const out = [];
  document.querySelectorAll('svg.ks-schema').forEach((svg, si) => {
    const rects = [...svg.querySelectorAll('rect')].filter(r => !r.classList.contains('ks-bg')).map(r => {
      const b = r.getBBox(); return {x: b.x, y: b.y, w: b.width, h: b.height, cls: r.getAttribute('class') || ''};
    });
    const W = svg.viewBox.baseVal.width, H = svg.viewBox.baseVal.height;
    const inside = (p, r, m = 0) => p.x >= r.x - m && p.x <= r.x + r.w + m && p.y >= r.y - m && p.y <= r.y + r.h + m;
    svg.querySelectorAll('text').forEach(t => {
      if (t.style.display === 'none' || !t.textContent.trim()) return;
      if (t.hasAttribute('data-fr') && (!t.getAttribute('data-fr').trim() || !t.getAttribute('data-en').trim()))
        out.push(`schéma ${si} : traduction vide « ${t.textContent} »`);
      const b = t.getBBox();
      const anchor = {x: b.x + 1, y: b.y + b.height / 2};
      const owners = rects.filter(r => inside(anchor, r)).sort((a, c) => a.w * a.h - c.w * c.h);
      const box = owners[0] || {x: 0, y: 0, w: W, h: H, cls: 'canvas'};
      if (b.x < box.x - 1 || b.y < box.y - 1 || b.x + b.width > box.x + box.w + 1 || b.y + b.height > box.y + box.h + 1)
        out.push(`schéma ${si} : texte hors de sa boîte (${box.cls}) « ${t.textContent} » ` +
                 `[${Math.round(b.x)},${Math.round(b.y)} ${Math.round(b.width)}×${Math.round(b.height)}]`);
    });
    const onEdge = (p) => rects.some(r => inside(p, r, 2) && (Math.abs(p.x - r.x) <= 2 || Math.abs(p.x - r.x - r.w) <= 2 ||
                                                         Math.abs(p.y - r.y) <= 2 || Math.abs(p.y - r.y - r.h) <= 2));
    svg.querySelectorAll('line.ks-l').forEach(l => {
      const a = {x: +l.getAttribute('x1'), y: +l.getAttribute('y1')}, z = {x: +l.getAttribute('x2'), y: +l.getAttribute('y2')};
      const arrow = l.nextElementSibling && l.nextElementSibling.classList.contains('ks-arrow');
      if (!arrow) return;   // traits internes (liaisons de pile) : non contrôlés comme liens
      if (!onEdge(a)) out.push(`schéma ${si} : lien non relié au départ (${a.x},${a.y})`);
      if (!onEdge(z)) out.push(`schéma ${si} : pointe de lien non reliée (${z.x},${z.y})`);
    });
  });
  return out;
}
"""


def main():
    defauts = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        for scheme in ('light', 'dark'):
            for lang in ('fr', 'en'):
                for url in PAGES:
                    ctx = b.new_context(color_scheme=scheme, locale='fr-FR' if lang == 'fr' else 'en-US')
                    page = ctx.new_page()
                    page.goto(url)
                    page.select_option('#lang', lang)
                    defauts += [f'[{os.path.basename(url)} {lang}/{scheme}] {d}' for d in page.evaluate(JS)]
                    ctx.close()
        b.close()
    for d in defauts:
        print(d)
    print(f'{len(defauts)} défaut(s)')
    sys.exit(1 if defauts else 0)


if __name__ == '__main__':
    main()
