#!/usr/bin/env python3
"""Génère les schémas de kassette depuis une seule description :

- docs/schemas/architecture.svg et docs/schemas/bibliotheque.svg (valeurs d'exemple, français et anglais) ;
- docs/kassette-schemas.html : page autonome (choix FR / EN, thème clair ou sombre selon le système) ;
- kassette/api/static/schema.js et schema.css : les mêmes SVG pour l'interface, avec crochets data-k remplis par les valeurs réelles
  (K.schemaArchitecture / K.schemaLibrary).

Lisibilité : texte de 12 px au moins, couleurs portées par des classes (thème clair / sombre), jamais de gris sur
noir. Usage : python3 tools/docs/schemas.py
"""
from __future__ import annotations

import html
import json
import os

RACINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))

CSS = """
.ks-bg{fill:var(--ks-bg)} .ks-box{fill:var(--ks-panel);stroke:var(--ks-line);stroke-width:1.5}
.ks-app{fill:var(--ks-panel2);stroke:var(--ks-accent);stroke-width:2}
.ks-layer{fill:var(--ks-panel);stroke:var(--ks-line);stroke-width:1}
.ks-hot{fill:var(--ks-panel);stroke:var(--ks-accent);stroke-width:1.5}
.ks-t{fill:var(--ks-fg);font-size:14px} .ks-s{fill:var(--ks-fg2);font-size:13px} .ks-h{fill:var(--ks-fg);font-size:16px;font-weight:600}
.ks-m{fill:var(--ks-fg);font-size:12.5px;font-family:ui-monospace,Menlo,Consolas,monospace}
.ks-a{fill:var(--ks-accent);font-size:13px;font-weight:600}
.ks-l{stroke:var(--ks-accent);stroke-width:2.5;fill:none} .ks-l2{stroke:var(--ks-fg2);stroke-width:1.5;fill:none;stroke-dasharray:5 4}
.ks-arrow{fill:var(--ks-accent)} .ks-slot{fill:var(--ks-slot);stroke:var(--ks-line);stroke-width:1}
.ks-tape{fill:var(--ks-tape);stroke:#2a7ab0;stroke-width:1} .ks-led{fill:#4cc33a} .ks-off{fill:var(--ks-line)}
.ks-ok{fill:var(--ks-ok);font-size:13px;font-weight:600} .ks-warn{fill:var(--ks-warn);font-size:13px;font-weight:600}
"""
VARS_LIGHT = ('--ks-bg:#f3f6f8;--ks-panel:#ffffff;--ks-panel2:#eef4f8;--ks-line:#8fa3b1;--ks-fg:#17242b;'
              '--ks-fg2:#3d4f5b;--ks-accent:#0b74b0;--ks-slot:#e4ebf0;--ks-tape:#fdfdfd;--ks-ok:#2e7d1e;--ks-warn:#9a5b00')
VARS_DARK = ('--ks-bg:#17242b;--ks-panel:#21333b;--ks-panel2:#1b2a31;--ks-line:#6b7f8d;--ks-fg:#e9ecef;'
             '--ks-fg2:#c5d0d8;--ks-accent:#4aaed9;--ks-slot:#2a3f49;--ks-tape:#e9ecef;--ks-ok:#7cc142;--ks-warn:#f0a03c')


def txt(x, y, fr, en=None, cls='ks-t', k=None, anchor=None):
    en = fr if en is None else en
    a = f' text-anchor="{anchor}"' if anchor else ''
    kk = f' data-k="{k}"' if k else ''
    return (f'<text x="{x}" y="{y}" class="{cls}"{a}{kk} data-fr="{html.escape(fr)}" data-en="{html.escape(en)}">'
            f'{html.escape(en)}</text>')


def arrow(x1, y1, x2, y2, cls='ks-l'):
    return (f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" class="{cls}"/>'
            f'<polygon class="ks-arrow" points="{x2},{y2} {x2 - 10},{y2 - 6} {x2 - 10},{y2 + 6}"/>')


def architecture() -> str:
    W, H = 1100, 600
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" class="ks-schema" '
         f'aria-label="kassette architecture">', f'<rect class="ks-bg" width="{W}" height="{H}"/>']
    # navigateur
    o.append('<rect class="ks-box" x="20" y="30" width="270" height="88" rx="4"/>')
    o.append(txt(36, 58, "Navigateur de l'administrateur", "Administrator's browser", 'ks-h'))
    o.append(txt(36, 82, 'interface web HTTPS, FR / EN', 'HTTPS web interface, FR / EN', 'ks-s'))
    o.append(txt(36, 104, 'https://192.0.2.10/', k='url', cls='ks-m'))
    # serveurs de sauvegarde
    o.append('<rect class="ks-box" x="20" y="200" width="270" height="300" rx="4"/>')
    o.append(txt(36, 228, 'Logiciels de sauvegarde', 'Backup software', 'ks-h'))
    # compatibilité : « testé » seulement pour ce qui a été essayé de bout en bout (guide, section 8)
    o.append(txt(36, 252, 'testés : Veeam B&R 13, Bareos 26', 'tested: Veeam B&R 13, Bareos 26', 'ks-ok'))
    o.append(txt(36, 274, 'prévu : kastel (fonction bande)', 'planned: kastel (tape support)', 'ks-s'))
    o.append(txt(36, 294, 'pilote SCSI standard : Bacula,', 'standard SCSI driver: Bacula,', 'ks-s'))
    o.append(txt(36, 312, 'Commvault…', 'Commvault…', 'ks-s'))
    o.append(txt(36, 340, 'Initiateurs autorisés : 2', 'Allowed initiators: 2', 'ks-t', k='ini'))
    o.append(txt(36, 364, 'Sessions ouvertes : 1', 'Open sessions: 1', 'ks-ok', k='sess'))
    for i in range(4):
        o.append(txt(36, 390 + i * 20, ['iqn.1993-08.org.debian:01:client', 'iqn.1991-05.com.microsoft:veeam', '', ''][i],
                     k=f'iqn{i}', cls='ks-m'))
    o.append(txt(36, 472, 'pilotes : st / sg (Linux),', 'drivers: st / sg (Linux),', 'ks-s'))
    o.append(txt(36, 490, 'IBM ou SCSI natif (Windows)', 'IBM or native SCSI (Windows)', 'ks-s'))
    # liens
    o.append(arrow(290, 74, 500, 74))
    o.append(txt(300, 64, 'HTTPS 443', cls='ks-a'))
    o.append(arrow(290, 325, 500, 325))
    o.append(txt(300, 312, 'iSCSI TCP 3260', cls='ks-a'))
    o.append(txt(300, 346, 'CHAP par initiateur', 'CHAP per initiator', 'ks-s'))
    o.append(txt(300, 368, '192.0.2.10:3260', k='portal', cls='ks-m'))
    # appliance
    o.append('<rect class="ks-app" x="500" y="20" width="580" height="560" rx="6"/>')
    o.append(txt(520, 50, 'kassette — appliance Debian 13 (OVA)', 'kassette — Debian 13 appliance (OVA)', 'ks-h'))
    o.append(txt(520, 72, 'kassette · 192.0.2.10 · version 0.1.0', k='app', cls='ks-s'))
    layers = [
        (90, "kassette-api : interface et API (utilisateur kassette, TOTP facultatif)", 'kassette-api: web interface and API (kassette user, optional TOTP)', 'ks-layer', None),
        (150, 'kassette-agent : moteur root, socket Unix, liste fermée', 'kassette-agent: root engine, Unix socket, closed list', 'ks-layer', None),
        (210, 'fichiers mhVTL générés : device.conf, library_contents, fabrics.conf', 'generated mhVTL files: device.conf, library_contents, fabrics.conf', 'ks-layer', None),
        (270, 'LIO : cible iSCSI (une par bibliothèque), ACL, CHAP', 'LIO: iSCSI target (one per library), ACL, CHAP', 'ks-hot', 'tgt'),
        (330, 'TCMU (target_core_user) ↔ mhvtl_tcmu_handler', 'TCMU (target_core_user) ↔ mhvtl_tcmu_handler', 'ks-layer', None),
        (390, 'mhVTL : vtllibrary (changeur) · vtltape × lecteurs', 'mhVTL: vtllibrary (changer) · vtltape × drives', 'ks-hot', 'daemons'),
        (450, 'Cartouches virtuelles : /var/lib/kassette/cartridges', 'Virtual cartridges: /var/lib/kassette/cartridges', 'ks-layer', 'disk'),
    ]
    for y, fr, en, cls, k in layers:
        o.append(f'<rect class="{cls}" x="520" y="{y}" width="540" height="48" rx="3"/>')
        o.append(txt(536, y + 21, fr, en, 'ks-t'))
        sub = {'tgt': ('1 cible · 3 LUN (changeur + 2 lecteurs)', '1 target · 3 LUNs (changer + 2 drives)'),
               'daemons': ('bibliothèques : 1 · lecteurs : 2 · actifs', 'libraries: 1 · drives: 2 · running'),
               'disk': ('occupé : 0,3 Go sur 100 Go', 'used: 0.3 GB of 100 GB')}.get(k)
        if sub:
            o.append(txt(536, y + 40, sub[0], sub[1], 'ks-s', k=k))
    for y in (138, 198, 258, 318, 378, 438):
        o.append(f'<line x1="790" y1="{y}" x2="790" y2="{y + 12}" class="ks-l"/>')
    o.append(txt(520, 522, 'Moteur SCSI : mhVTL (GPL-2.0), programme séparé',
                 'SCSI engine: mhVTL (GPL-2.0), a separate program', 'ks-s'))
    o.append(txt(520, 542, 'piloté par kassette (AGPL-3.0-or-later).', 'driven by kassette (AGPL-3.0-or-later).', 'ks-s'))
    o.append(txt(520, 562, 'Aucun module noyau hors arbre : modules LIO du noyau Debian.',
                 'No out-of-tree kernel module: LIO modules of the Debian kernel.', 'ks-s'))
    o.append('</svg>')
    return '\n'.join(o)


def bibliotheque() -> str:
    W, H = 1100, 560
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" class="ks-schema" '
         f'aria-label="kassette library">', f'<rect class="ks-bg" width="{W}" height="{H}"/>']
    o.append('<rect class="ks-box" x="20" y="40" width="250" height="200" rx="4"/>')
    o.append(txt(36, 68, 'Serveur de sauvegarde', 'Backup server', 'ks-h'))
    o.append(txt(36, 94, 'voit :', 'sees:', 'ks-s'))
    o.append(txt(36, 118, '1 changeur (/dev/sch0)', '1 changer (/dev/sch0)', 'ks-t', k='sees1'))
    o.append(txt(36, 142, '2 lecteurs (/dev/nst0…)', '2 drives (/dev/nst0…)', 'ks-t', k='sees2'))
    o.append(txt(36, 170, 'inventaire, chargement,', 'inventory, load,', 'ks-s'))
    o.append(txt(36, 190, 'écriture, lecture, éjection', 'write, read, eject', 'ks-s'))
    o.append(arrow(270, 140, 338, 140))
    o.append(txt(276, 128, 'iSCSI', cls='ks-a'))
    # cible
    o.append('<rect class="ks-hot" x="340" y="40" width="250" height="200" rx="4"/>')
    o.append(txt(356, 68, 'Cible iSCSI', 'iSCSI target', 'ks-h'))
    o.append(txt(356, 92, '…:kassette.lib1', k='target', cls='ks-m'))
    o.append(txt(356, 120, 'LUN 0 : changeur', 'LUN 0: changer', 'ks-t'))
    o.append(txt(356, 144, 'LUN 1 à 2 : lecteurs', 'LUN 1 to 2: drives', 'ks-t', k='luns'))
    o.append(txt(356, 172, 'ACL : 2 initiateurs, CHAP', 'ACL: 2 initiators, CHAP', 'ks-s', k='acl'))
    o.append(txt(356, 196, 'sessions : 1', 'sessions: 1', 'ks-ok', k='sess'))
    o.append(arrow(590, 140, 658, 140))
    # bibliothèque
    o.append('<rect class="ks-app" x="660" y="20" width="420" height="520" rx="6"/>')
    o.append(txt(676, 48, 'Bibliothèque lib1 — IBM 03584L32', 'Library lib1 — IBM 03584L32', 'ks-h', k='libname'))
    o.append(txt(676, 70, 'LTO-9 · 24 emplacements · porte 4', 'LTO-9 · 24 slots · I/E 4', 'ks-s', k='libshape'))
    o.append(txt(676, 100, 'Lecteurs', 'Drives', 'ks-a'))
    for i in range(4):
        x = 676 + i * 98
        o.append(f'<g data-k="drive{i}"><rect class="ks-box" x="{x}" y="110" width="88" height="58" rx="3"/>'
                 f'<circle class="{"ks-led" if i == 0 else "ks-off"}" data-k="led{i}" cx="{x + 76}" cy="122" r="5"/>')
        o.append(txt(x + 8, 130, f'{i + 1}', cls='ks-t'))
        o.append(f'<rect class="ks-slot" x="{x + 8}" y="140" width="72" height="18" rx="2"/>')
        o.append(txt(x + 12, 154, 'KAS000L9' if i == 0 else '', k=f'dbc{i}', cls='ks-m') + '</g>')
    o.append(txt(676, 192, 'Bras robotisé', 'Robotic arm', 'ks-a'))
    o.append('<line x1="676" y1="204" x2="1060" y2="204" class="ks-l2"/><line x1="676" y1="214" x2="1060" y2="214" class="ks-l2"/>')
    o.append('<rect x="760" y="200" width="44" height="18" rx="2" class="ks-arrow"/>')
    o.append(txt(676, 244, 'Emplacements de stockage', 'Storage slots', 'ks-a'))
    for r in range(4):
        for c in range(8):
            x, y = 676 + c * 48, 254 + r * 34
            full = r * 8 + c < 10
            o.append(f'<rect class="{"ks-tape" if full else "ks-slot"}" x="{x}" y="{y}" width="42" height="26" rx="2"/>')
    o.append(txt(676, 410, '10 cartouches sur 24 emplacements', '10 cartridges in 24 slots', 'ks-s', k='slots'))
    o.append(txt(676, 440, "Porte d'import / export", 'Import/export station', 'ks-a'))
    for i in range(4):
        o.append(f'<rect class="ks-slot" x="{676 + i * 60}" y="450" width="52" height="26" rx="2"/>')
    o.append(txt(676, 500, 'ouverte par kassette, utilisée par le logiciel', 'opened by kassette, used by the software', 'ks-s'))
    o.append(txt(676, 522, 'codes-barres LTO : KAS000L9 … , CLN001CU', 'LTO barcodes: KAS000L9 … , CLN001CU', 'ks-s', k='bcs'))
    o.append(txt(20, 300, 'Chaque cartouche est un dossier', 'Each cartridge is a folder', 'ks-t'))
    o.append(txt(20, 322, '(data, indx, meta) sur le disque', '(data, indx, meta) on the disk', 'ks-t'))
    o.append(txt(20, 344, 'des cartouches de l\'appliance.', 'of the appliance cartridge disk.', 'ks-t'))
    o.append(txt(20, 380, 'Une bibliothèque = une cible iSCSI', 'One library = one iSCSI target', 'ks-s'))
    o.append(txt(20, 402, '= une liste d\'initiateurs autorisés.', '= one list of allowed initiators.', 'ks-s'))
    o.append(txt(20, 424, 'Une génération LTO par bibliothèque.', 'One LTO generation per library.', 'ks-s'))
    o.append('</svg>')
    return '\n'.join(o)


def standalone(svgs: dict[str, str]) -> str:
    body = ''.join(f'<section><h2 data-fr="{html.escape(fr)}" data-en="{html.escape(en)}">{html.escape(en)}</h2>'
                   f'<div class="schema">{svg}</div></section>' for (fr, en), svg in svgs.items())
    theme_js = open(os.path.join(RACINE, 'kassette', 'api', 'static', 'theme.js'), encoding='utf-8').read()
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark"><title>kassette — schemas</title>
<script>{theme_js}</script>
<style>
:root{{{VARS_LIGHT};color-scheme:light}} :root[data-theme="dark"]{{{VARS_DARK};color-scheme:dark}}
@media (prefers-color-scheme: dark){{:root:not([data-theme]){{{VARS_DARK}}}}}
body{{margin:0;padding:20px 28px;background:var(--ks-bg);color:var(--ks-fg);font-family:"Segoe UI","Noto Sans",Roboto,Arial,sans-serif;font-size:15px}}
h1{{font-weight:300}} h2{{font-weight:400}} .schema svg{{width:100%;height:auto;max-width:1100px}}
.bar{{display:flex;gap:16px;align-items:center;flex-wrap:wrap}} label{{font-size:14px}}
select{{font:inherit;font-size:14px;background:var(--ks-panel);color:var(--ks-fg);border:1px solid var(--ks-line);padding:4px 8px;border-radius:3px}}
text{{font-family:"Segoe UI","Noto Sans",Roboto,Arial,sans-serif}}
{CSS}
</style></head><body>
<h1>kassette</h1>
<div class="bar">
<label><span data-fr="Langue" data-en="Language">Language</span>
<select id="lang"><option value="en">English</option><option value="fr">Français</option></select></label>
<label><span data-fr="Thème" data-en="Theme">Theme</span>
<select id="theme"><option value="auto" data-fr="Auto (système)" data-en="Auto (system)">Auto (system)</option>
<option value="light" data-fr="Clair" data-en="Light">Light</option><option value="dark" data-fr="Sombre" data-en="Dark">Dark</option></select></label>
</div>
{{body}}
<script>
(function(){{
var KEY='kassette-lang';
function lang(l){{document.documentElement.lang=l;document.querySelectorAll('[data-'+l+']').forEach(function(e){{e.textContent=e.getAttribute('data-'+l)}});document.getElementById('lang').value=l}}
var s=null;try{{s=localStorage.getItem(KEY)}}catch(e){{}}
lang(s==='fr'||s==='en'?s:((navigator.language||'en').slice(0,2)==='fr'?'fr':'en'));
document.getElementById('lang').onchange=function(){{try{{localStorage.setItem(KEY,this.value)}}catch(e){{}}lang(this.value)}};
var th=document.getElementById('theme');th.value=window.KTheme.get();th.onchange=function(){{window.KTheme.set(this.value)}};
}})();
</script></body></html>
""".replace('{body}', body)


def ui_module(arch: str, lib: str) -> str:
    return f"""/* kassette — schémas vivants de l'interface. FICHIER GÉNÉRÉ par tools/docs/schemas.py : ne pas modifier à la main.
   Les textes portent data-fr / data-en ; les crochets data-k reçoivent les valeurs réelles. */
(function () {{
  'use strict';
  const K = window.K = window.K || {{}};
  const ARCH = {json.dumps(arch)};
  const LIB = {json.dumps(lib)};
  function mount(el, svg) {{
    if (!el.querySelector('svg')) {{
      const doc = new DOMParser().parseFromString(svg, 'image/svg+xml');
      el.innerHTML = '';
      el.appendChild(document.importNode(doc.documentElement, true));
    }}
    const l = K.lang();
    el.querySelectorAll('[data-' + l + ']').forEach(e => {{ e.textContent = e.getAttribute('data-' + l); }});
    return el.querySelector('svg');
  }}
  function set(svg, k, v, cls) {{
    svg.querySelectorAll('[data-k="' + k + '"]').forEach(e => {{
      if (v === null) {{ e.style.display = 'none'; return; }}
      e.style.display = '';
      if (typeof v === 'string') e.textContent = v;
      if (cls) e.setAttribute('class', cls);
    }});
  }}
  K.schemaArchitecture = function (el, v) {{
    const svg = mount(el, ARCH);
    Object.entries(v).forEach(([k, x]) => set(svg, k, Array.isArray(x) ? x[0] : x, Array.isArray(x) ? x[1] : null));
  }};
  K.schemaLibrary = function (el, v) {{
    const svg = mount(el, LIB);
    Object.entries(v).forEach(([k, x]) => set(svg, k, Array.isArray(x) ? x[0] : x, Array.isArray(x) ? x[1] : null));
  }};
}})();
"""


def main():
    arch, lib = architecture(), bibliotheque()
    def own(svg):   # SVG autonome : styles et variables (clair / sombre) embarqués
        style = (f'<style>svg{{{VARS_LIGHT}}} @media (prefers-color-scheme: dark){{svg{{{VARS_DARK}}}}} '
                 f'text{{font-family:"Segoe UI","Noto Sans",Roboto,Arial,sans-serif}} {CSS}</style>')
        return svg.replace('>', '>' + style, 1)
    out = os.path.join(RACINE, 'docs', 'schemas')
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, 'architecture.svg'), 'w').write(own(arch) + '\n')
    open(os.path.join(out, 'bibliotheque.svg'), 'w').write(own(lib) + '\n')
    open(os.path.join(RACINE, 'docs', 'kassette-schemas.html'), 'w').write(standalone({
        ("Architecture de l'appliance", 'Appliance architecture'): arch,
        ('Bibliothèque, robot, lecteurs et export iSCSI', 'Library, robot, drives and iSCSI export'): lib}))
    open(os.path.join(RACINE, 'kassette', 'api', 'static', 'schema.js'), 'w').write(ui_module(arch, lib))
    open(os.path.join(RACINE, 'kassette', 'api', 'static', 'schema.css'), 'w').write(
        '/* FICHIER GÉNÉRÉ par tools/docs/schemas.py */\n'
        '.schema { --ks-bg: var(--panel2); --ks-panel: var(--panel); --ks-panel2: var(--bg); --ks-line: var(--slot-line);'
        ' --ks-fg: var(--fg); --ks-fg2: var(--fg2); --ks-accent: var(--accent); --ks-slot: var(--slot);'
        ' --ks-tape: var(--tape); --ks-ok: var(--ok); --ks-warn: var(--warn); }\n' + CSS.strip() + '\n')
    print('schémas écrits')


if __name__ == '__main__':
    main()
