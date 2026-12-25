#!/usr/bin/env python3
"""Génère la documentation des ports de kassette depuis kassette/ports.py (source unique) :

- docs/schemas/ports-meme-reseau.svg, ports-reseau-dedie.svg, ports-pare-feu.svg : une façon de déployer par
  schéma, chaque flux étiqueté port/TCP ou port/UDP (TCP : trait plein bleu ; UDP : tirets orange), légende ;
- docs/kassette-ports.html : page autonome (tableau, schémas, règles de pare-feu ; FR / EN, thème Auto / Clair /
  Sombre) ;
- docs/ports.md : la même chose en français pour le dépôt ;
- kassette/api/static/ports-schemas.js : les schémas pour la page « Ports » de l'interface.

Contrôle : python3 tools/docs/check-schemas.py (textes dans leurs boîtes, liens reliés aux deux bouts, FR / EN).
Usage : python3 tools/docs/ports.py
"""
from __future__ import annotations

import html
import importlib.util
import json
import math
import os
import sys

RACINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, RACINE)
from kassette import ports  # noqa: E402

_spec = importlib.util.spec_from_file_location('schemas', os.path.join(os.path.dirname(__file__), 'schemas.py'))
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)
txt = S.txt

CSS = S.CSS + """
.ks-udp{stroke:var(--ks-warn);stroke-dasharray:8 5} .ks-arrow-udp{fill:var(--ks-warn)}
.ks-u{fill:var(--ks-warn);font-size:13px;font-weight:600}
.ks-zone{fill:none;stroke:var(--ks-fg2);stroke-width:1.5;stroke-dasharray:3 4}
.ks-fw{fill:var(--ks-panel);stroke:var(--ks-warn);stroke-width:2}
.ks-leg-tcp{stroke:var(--ks-accent);stroke-width:2.5} .ks-leg-udp{stroke:var(--ks-warn);stroke-width:2.5;stroke-dasharray:8 5}
"""
W, H = 1100, 560


def flow(x1, y1, x2, y2, udp=False):
    """Lien orienté (pointe en x2, y2) ; TCP plein, UDP en tirets."""
    a = math.atan2(y2 - y1, x2 - x1)
    p = [(x2, y2), (x2 - 11 * math.cos(a) + 6 * math.sin(a), y2 - 11 * math.sin(a) - 6 * math.cos(a)),
         (x2 - 11 * math.cos(a) - 6 * math.sin(a), y2 - 11 * math.sin(a) + 6 * math.cos(a))]
    pts = ' '.join(f'{x:.1f},{y:.1f}' for x, y in p)
    return (f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" class="ks-l{" ks-udp" if udp else ""}"/>'
            f'<polygon class="ks-arrow{" ks-arrow-udp" if udp else ""}" points="{pts}"/>')


def label(x, y, fr, en=None, udp=False):
    return txt(x, y, fr, en, 'ks-u' if udp else 'ks-a')


def box(x, y, w, h, fr, en, sub=None, cls='ks-box'):
    o = [f'<rect class="{cls}" x="{x}" y="{y}" width="{w}" height="{h}" rx="4"/>', txt(x + 14, y + 26, fr, en, 'ks-h')]
    for i, (sf, se) in enumerate(sub or []):
        o.append(txt(x + 14, y + 48 + i * 19, sf, se, 'ks-s'))
    return o


def legend(y):
    return ['<rect class="ks-box" x="20" y="' + str(y) + '" width="1060" height="40" rx="4"/>',
            f'<line x1="40" y1="{y + 20}" x2="100" y2="{y + 20}" class="ks-leg-tcp"/>',
            txt(110, y + 25, 'TCP (trait plein)', 'TCP (solid line)', 'ks-t'),
            f'<line x1="290" y1="{y + 20}" x2="350" y2="{y + 20}" class="ks-leg-udp"/>',
            txt(360, y + 25, 'UDP (tirets)', 'UDP (dashed line)', 'ks-t'),
            txt(520, y + 25, 'flèche : sens de la connexion (qui l\'ouvre → qui écoute)',
                'arrow: connection direction (opener → listener)', 'ks-s')]


def svg(title_en, body):
    return '\n'.join([f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" class="ks-schema" '
                      f'aria-label="{html.escape(title_en)}">', f'<rect class="ks-bg" width="{W}" height="{H}"/>']
                     + body + ['</svg>'])


APPL_SUB = [('Debian 13 · interface web 443/TCP', 'Debian 13 · web interface 443/TCP'),
            ('cible iSCSI 3260/TCP', 'iSCSI target 3260/TCP'), ('SSH 22/TCP (facultatif)', 'SSH 22/TCP (optional)')]
INFRA_SUB = [('DNS 53/UDP+TCP', 'DNS 53/UDP+TCP'), ('NTP 123/UDP', 'NTP 123/UDP'), ('DHCP 67/UDP (si DHCP)', 'DHCP 67/UDP (if DHCP)')]


def meme_reseau():
    o = []
    o += box(20, 40, 280, 90, "Poste de l'administrateur", "Administrator workstation", [('navigateur, client SSH', 'browser, SSH client')])
    o += box(20, 200, 280, 90, 'Serveur de sauvegarde', 'Backup server', [('Veeam, Bareos… (initiateur iSCSI)', 'Veeam, Bareos… (iSCSI initiator)')])
    o += box(20, 360, 280, 110, 'Services du réseau', 'Network services', INFRA_SUB)
    o += box(700, 40, 380, 430, 'Appliance kassette', 'kassette appliance', APPL_SUB, 'ks-app')
    o.append(txt(714, 170, 'un seul réseau, une carte', 'one network, one network card', 'ks-s'))
    o.append(flow(300, 70, 700, 70)); o.append(label(320, 62, '443/TCP HTTPS'))
    o.append(flow(300, 105, 700, 105)); o.append(label(320, 97, '22/TCP SSH (facultatif)', '22/TCP SSH (optional)'))
    o.append(flow(300, 245, 700, 245)); o.append(label(320, 237, '3260/TCP iSCSI + CHAP'))
    o.append(flow(700, 385, 300, 385, True)); o.append(label(450, 377, '53/UDP+TCP DNS', udp=True))
    o.append(flow(700, 415, 300, 415, True)); o.append(label(450, 407, '123/UDP NTP', udp=True))
    o.append(flow(700, 445, 300, 445, True)); o.append(label(450, 437, '68→67/UDP DHCP', udp=True))
    o += legend(500)
    return svg('kassette ports: one network', o)


def reseau_dedie():
    o = ['<rect class="ks-zone" x="20" y="20" width="520" height="460" rx="6"/>',
         txt(34, 44, "Réseau d'administration", 'Administration network', 'ks-s'),
         '<rect class="ks-zone" x="560" y="20" width="520" height="460" rx="6"/>',
         txt(574, 44, 'Réseau de sauvegarde dédié (iSCSI)', 'Dedicated backup network (iSCSI)', 'ks-s')]
    o += box(40, 60, 250, 80, "Poste de l'administrateur", 'Administrator workstation', [('navigateur, SSH', 'browser, SSH')])
    o += box(40, 200, 250, 100, 'Services du réseau', 'Network services', [('DNS 53/UDP+TCP', 'DNS 53/UDP+TCP'), ('NTP 123/UDP', 'NTP 123/UDP')])
    o += box(450, 60, 220, 80, 'Routeur / pare-feu', 'Router / firewall', [('entre les deux réseaux', 'between both networks')], 'ks-fw')
    o += box(400, 330, 320, 90, 'Serveur de sauvegarde', 'Backup server',
             [('carte 1 : administration', 'card 1: administration'), ('carte 2 : sauvegarde (iSCSI)', 'card 2: backup (iSCSI)')])
    o += box(820, 60, 240, 400, 'Appliance kassette', 'kassette appliance',
             [('une carte, réseau', 'one card, backup'), ('de sauvegarde', 'network'), ('portail iSCSI limité', 'iSCSI portal limited'),
              ('aux réseaux autorisés', 'to allowed networks')], 'ks-app')
    o.append(flow(290, 90, 450, 90)); o.append(label(300, 82, '443/TCP · 22/TCP'))
    o.append(flow(670, 90, 820, 90)); o.append(label(680, 82, '443 · 22/TCP'))
    o.append(flow(720, 375, 820, 375)); o.append(label(728, 367, '3260/TCP'))
    o.append(flow(820, 125, 670, 125, True)); o.append(label(684, 160, '53/UDP+TCP', udp=True)); o.append(label(684, 180, '123/UDP', udp=True))
    o.append(flow(450, 125, 290, 240, True)); o.append(label(60, 178, '53/UDP+TCP · 123/UDP', udp=True))
    o += legend(500)
    return svg('kassette ports: dedicated backup network', o)


def pare_feu():
    o = ['<rect class="ks-zone" x="20" y="20" width="430" height="460" rx="6"/>',
         txt(34, 44, "Zone d'administration", 'Administration zone', 'ks-s'),
         '<rect class="ks-zone" x="650" y="20" width="430" height="460" rx="6"/>',
         txt(664, 44, 'Zone de sauvegarde', 'Backup zone', 'ks-s')]
    o += box(40, 70, 280, 80, "Poste de l'administrateur", 'Administrator workstation', [('navigateur, SSH', 'browser, SSH')])
    o += box(40, 320, 280, 110, 'Services du réseau', 'Network services', [('DNS 53/UDP+TCP', 'DNS 53/UDP+TCP'), ('NTP 123/UDP', 'NTP 123/UDP')])
    o += box(480, 60, 140, 390, 'Pare-feu', 'Firewall', [('règles :', 'rules:'), ('443/TCP', '443/TCP'), ('22/TCP', '22/TCP'),
                                                        ('53/UDP+TCP', '53/UDP+TCP'), ('123/UDP', '123/UDP'), ('3260 : non', '3260: no')], 'ks-fw')
    o += box(700, 70, 360, 80, 'Serveur de sauvegarde', 'Backup server', [('initiateur iSCSI', 'iSCSI initiator')])
    o += box(700, 250, 360, 190, 'Appliance kassette', 'kassette appliance', APPL_SUB, 'ks-app')
    o.append(flow(320, 110, 480, 110)); o.append(label(330, 102, '443 · 22/TCP'))
    o.append(flow(620, 290, 700, 290)); o.append(label(626, 282, '443'))
    o.append(flow(880, 150, 880, 250)); o.append(label(890, 205, '3260/TCP iSCSI (même zone)', '3260/TCP iSCSI (same zone)'))
    o.append(flow(700, 400, 620, 400, True)); o.append(label(626, 392, 'DNS, NTP', udp=True))
    o.append(flow(480, 380, 320, 380, True)); o.append(label(330, 372, '53/UDP+TCP', udp=True)); o.append(label(330, 400, '123/UDP', udp=True))
    o += legend(500)
    return svg('kassette ports: firewall between zones', o)


DIAGRAMS = [('ports-meme-reseau', ('Appliance et serveur de sauvegarde sur le même réseau', 'Appliance and backup server on the same network'), meme_reseau),
            ('ports-reseau-dedie', ('Réseau de sauvegarde (iSCSI) dédié', 'Dedicated backup (iSCSI) network'), reseau_dedie),
            ('ports-pare-feu', ("Pare-feu entre la zone d'administration et la zone de sauvegarde", 'Firewall between the administration and backup zones'), pare_feu)]

HEAD = [('Source', 'Source'), ('Destination', 'Destination'), ('Port', 'Port'), ('Protocole', 'Protocol'), ('Sens', 'Direction'),
        ('Service', 'Service'), ('Obligatoire', 'Required'), ('Chiffré', 'Encrypted'), ('Où le changer', 'Where to change it')]


def cells(f, lang):
    i = 0 if lang == 'en' else 1
    yes, no = (('yes', 'no'), ('oui', 'non'))[i]
    sens = {'in': ('incoming', 'entrant'), 'out': ('outgoing', 'sortant')}[f['dir']][i]
    req = yes if f['required'] else ('optional', 'facultatif')[i]
    return [f['src'][i], f['dst'][i], f['port'], f['proto'], sens, f['service'][i], req, yes if f['encrypted'] else no, f['change'][i]]


def page(svgs):
    theme_js = open(os.path.join(RACINE, 'kassette', 'api', 'static', 'theme.js'), encoding='utf-8').read()
    def both(fr, en):
        return f'<span data-fr="{html.escape(fr)}" data-en="{html.escape(en)}">{html.escape(en)}</span>'
    rows = ''.join('<tr>' + ''.join(f'<td>{both(fr, en)}</td>' for fr, en in zip(cells(f, 'fr'), cells(f, 'en'))) + '</tr>'
                   for f in ports.FLOWS)
    head = ''.join(f'<th>{both(fr, en)}</th>' for fr, en in HEAD)
    notes = ''.join(f'<li>{both(fr, en)}</li>' for en, fr in ports.NOTES)
    sch = ''.join(f'<section><h2>{both(fr, en)}</h2><div class="schema">{s}</div></section>' for (fr, en), s in svgs)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark"><title>kassette — ports</title>
<script>{theme_js}</script>
<style>
:root{{{S.VARS_LIGHT};color-scheme:light}} :root[data-theme="dark"]{{{S.VARS_DARK};color-scheme:dark}}
@media (prefers-color-scheme: dark){{:root:not([data-theme]){{{S.VARS_DARK}}}}}
body{{margin:0;padding:20px 28px;background:var(--ks-bg);color:var(--ks-fg);font-family:"Segoe UI","Noto Sans",Roboto,Arial,sans-serif;font-size:15px}}
h1{{font-weight:300}} h2{{font-weight:400}} .schema svg{{width:100%;height:auto;max-width:1100px}}
table{{border-collapse:collapse;font-size:14px;max-width:1400px}} th,td{{border:1px solid var(--ks-line);padding:6px 8px;text-align:left;vertical-align:top}}
th{{background:var(--ks-panel2)}} pre{{background:var(--ks-panel);border:1px solid var(--ks-line);padding:10px;overflow:auto;font-size:13px}}
.bar{{display:flex;gap:16px;align-items:center;flex-wrap:wrap}} label{{font-size:14px}}
select{{font:inherit;font-size:14px;background:var(--ks-panel);color:var(--ks-fg);border:1px solid var(--ks-line);padding:4px 8px;border-radius:3px}}
text{{font-family:"Segoe UI","Noto Sans",Roboto,Arial,sans-serif}}
{CSS}
</style></head><body>
<h1>kassette — {both('ports et flux réseau', 'ports and network flows')}</h1>
<div class="bar">
<label>{both('Langue', 'Language')} <select id="lang"><option value="en">English</option><option value="fr">Français</option></select></label>
<label>{both('Thème', 'Theme')} <select id="theme"><option value="auto" data-fr="Auto (système)" data-en="Auto (system)">Auto (system)</option>
<option value="light" data-fr="Clair" data-en="Light">Light</option><option value="dark" data-fr="Sombre" data-en="Dark">Dark</option></select></label>
</div>
<h2>{both('Flux', 'Flows')}</h2>
<table><tr>{head}</tr>{rows}</table>
<ul>{notes}</ul>
{sch}
<h2>{both('Règles de pare-feu', 'Firewall rules')}</h2>
<h3>{both("Pare-feu de l'appliance (livré, nftables)", 'Appliance firewall (shipped, nftables)')}</h3>
<pre>{html.escape(open(os.path.join(RACINE, 'packaging', 'debian', 'kassette.nft'), encoding='utf-8').read())}</pre>
<h3>{both('Pare-feu entre les zones (exemple nftables)', 'Firewall between zones (nftables example)')}</h3>
<pre>{html.escape(ports.nftables_rules())}</pre>
<h3>{both('Serveur de sauvegarde Windows (Veeam)', 'Windows backup server (Veeam)')}</h3>
<pre>{html.escape(ports.windows_rules())}</pre>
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
"""


def markdown():
    o = ['# Ports et flux réseau de kassette', '',
         'Document généré par `tools/docs/ports.py` depuis `kassette/ports.py` (source unique, aussi affichée dans la page '
         '« Ports » de l\'interface). Relevé sur l\'appliance : `ss -tulpn`, pare-feu nftables livré, configuration des '
         'services. Page autonome avec sélecteurs de langue et de thème : [`kassette-ports.html`](kassette-ports.html).', '',
         '| ' + ' | '.join(fr for fr, _ in HEAD) + ' |', '|' + '---|' * len(HEAD)]
    for f in ports.FLOWS:
        o.append('| ' + ' | '.join(c.replace('|', '\\|') for c in cells(f, 'fr')) + ' |')
    o.append('')
    o += [f'- {fr}' for _en, fr in ports.NOTES]
    o.append('')
    o.append('## Façons de déployer')
    o.append('')
    for name, (fr, _en), _fn in DIAGRAMS:
        o += [f'### {fr}', '', f'![{fr}](schemas/{name}.svg)', '']
    o += ['Légende : TCP en trait plein bleu, UDP en tirets orange ; la flèche va de celui qui ouvre la connexion à celui '
          'qui écoute.', '', '## Règles de pare-feu', '', "### Pare-feu de l'appliance (livré)", '',
          'Fichier `/usr/share/kassette/kassette.nft`, chargé par `kassette-firewall.service` :', '', '```',
          open(os.path.join(RACINE, 'packaging', 'debian', 'kassette.nft'), encoding='utf-8').read().rstrip(), '```', '',
          '### Pare-feu entre les zones (exemple nftables)', '', '```', ports.nftables_rules().rstrip(), '```', '',
          '### Serveur de sauvegarde Windows (Veeam)', '',
          "Le pare-feu Windows autorise le trafic sortant par défaut ; la règle n'est utile que si le profil bloque les "
          'sorties :', '', '```powershell', ports.windows_rules().rstrip(), '```', '',
          '### Tableau générique', '', '| Règle | Source | Destination | Port / protocole |', '|---|---|---|---|',
          "| Interface web | postes d'administration | appliance | 443/TCP |",
          "| SSH (facultatif) | postes d'administration | appliance | 22/TCP |",
          '| iSCSI | serveurs de sauvegarde | appliance | 3260/TCP |',
          '| DNS | appliance | serveurs DNS | 53/UDP, 53/TCP |',
          '| NTP | appliance | serveurs NTP | 123/UDP |',
          '| DHCP (si DHCP) | appliance | serveur DHCP | 68→67/UDP |', '']
    return '\n'.join(o)


def main():
    svgs = []
    out = os.path.join(RACINE, 'docs', 'schemas')
    style = (f'<style>svg{{{S.VARS_LIGHT}}} @media (prefers-color-scheme: dark){{svg{{{S.VARS_DARK}}}}} '
             f'text{{font-family:"Segoe UI","Noto Sans",Roboto,Arial,sans-serif}} {CSS}</style>')
    ui = {}
    for name, titles, fn in DIAGRAMS:
        s = fn()
        svgs.append((titles, s))
        ui[name] = {'fr': titles[0], 'en': titles[1], 'svg': s}
        open(os.path.join(out, name + '.svg'), 'w').write(s.replace('>', '>' + style, 1) + '\n')
    open(os.path.join(RACINE, 'docs', 'kassette-ports.html'), 'w').write(page(svgs))
    open(os.path.join(RACINE, 'docs', 'ports.md'), 'w').write(markdown())
    open(os.path.join(RACINE, 'kassette', 'api', 'static', 'ports-schemas.js'), 'w').write(
        "/* kassette — schémas de déploiement et ports. FICHIER GÉNÉRÉ par tools/docs/ports.py : ne pas modifier à la main. */\n"
        "(function () {\n  'use strict';\n  const K = window.K = window.K || {};\n"
        f"  K.PORT_SCHEMAS = {json.dumps(ui, ensure_ascii=False)};\n"
        "})();\n")
    open(os.path.join(RACINE, 'kassette', 'api', 'static', 'ports.css'), 'w').write(
        '/* FICHIER GÉNÉRÉ par tools/docs/ports.py */\n'
        '.schema { --ks-bg: var(--panel2); --ks-panel: var(--panel); --ks-panel2: var(--bg); --ks-line: var(--slot-line);'
        ' --ks-fg: var(--fg); --ks-fg2: var(--fg2); --ks-accent: var(--accent); --ks-slot: var(--slot);'
        ' --ks-tape: var(--tape); --ks-ok: var(--ok); --ks-warn: var(--warn); }\n' + CSS.strip() + '\n')
    print('ports : schémas, page, markdown, module de l\'interface écrits')


if __name__ == '__main__':
    main()
