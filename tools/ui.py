#!/usr/bin/env python3
"""Pilote l'interface web de kassette dans un navigateur (Playwright) : première installation, création de
bibliothèque, captures d'écran. Secrets de test dans .local/secrets.env (non versionné) :
KASSETTE_ADMIN_PASSWORD, KASSETTE_ADMIN_TOTP_<hôte>.

  tools/ui.py setup <url> --code XXXX-XXXX-XXXX      première installation (compte admin + TOTP)
  tools/ui.py create-library <url> --name N --iqn IQN [--profile ibm] [--generation LTO9] [--drives 2] [--slots 24]
                                                   [--cartridges 10] [--prefix KAS] [--capacity 51200]
  tools/ui.py shots <url> <dossier> [--prefix p] [--library ID]    captures (FR/EN, clair/sombre)
  tools/ui.py map <url> --library ID --insert BARCODE | --remove [BARCODE]
  tools/ui.py acces <url> <dossier> --mode password|totp|enrol [--user U] [--code C] [--totp-on]
                   accès administrateur (règle commune) : captures FR/EN clair/sombre de la connexion, de l'écran du QR
                   code, de l'enrôlement et de la carte « Compte administrateur », puis parcours réel jusqu'au bout
                   (mot de passe : KASSETTE_OVF_PASSWORD ; secret TOTP enregistré dans .local/secrets.env)
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import os
import re
import secrets
import struct
import sys
import time

from playwright.sync_api import sync_playwright

RACINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SECRETS = os.path.join(RACINE, '.local', 'secrets.env')


def env() -> dict:
    d = {}
    if os.path.exists(SECRETS):
        for l in open(SECRETS):
            if '=' in l and not l.startswith('#'):
                k, v = l.rstrip('\n').split('=', 1)
                d[k] = v
    return d


def env_set(k, v):
    d = env()
    d[k] = v
    os.makedirs(os.path.dirname(SECRETS), exist_ok=True)
    fd = os.open(SECRETS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write('# secrets de test de kassette (non versionné)\n')
        for kk, vv in d.items():
            f.write(f'{kk}={vv}\n')


def totp(secret: str) -> str:
    t = int(time.time())
    if t % 30 > 26:          # évite un code qui expire pendant la saisie
        time.sleep(31 - t % 30)
        t = int(time.time())
    key = base64.b32decode(secret + '=' * (-len(secret) % 8))
    h = hmac.new(key, struct.pack('>Q', t // 30), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return f'{(struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}'


def hostkey(url: str) -> str:
    return re.sub(r'[^A-Za-z0-9]', '_', url.split('//')[1].split('/')[0])


def browser(p, scheme='dark', locale='en-US'):
    b = p.chromium.launch()
    ctx = b.new_context(ignore_https_errors=True, color_scheme=scheme, locale=locale, viewport={'width': 1440, 'height': 1000})
    return b, ctx


def login(page, url):
    e = env()
    page.goto(url)
    page.wait_for_selector('form.login, #tabs a', timeout=20000)
    if page.query_selector('#nav a'):
        return
    page.fill('[name=username]', 'kassette-admin')
    page.fill('[name=password]', e['KASSETTE_ADMIN_PASSWORD'])
    page.fill('[name=totp]', totp(e['KASSETTE_ADMIN_TOTP_' + hostkey(url)]))
    page.click('button[type=submit]')
    page.wait_for_selector('#nav a', timeout=20000)


def cmd_setup(a):
    e = env()
    pw = e.get('KASSETTE_ADMIN_PASSWORD') or secrets.token_urlsafe(18)
    env_set('KASSETTE_ADMIN_PASSWORD', pw)
    with sync_playwright() as p:
        b, ctx = browser(p, 'light')
        page = ctx.new_page()
        page.goto(a.url)
        page.wait_for_selector('#main form')
        if a.shots:
            page.screenshot(path=os.path.join(a.shots, 'setup-1-code.png'))
        if page.query_selector('[name=code]'):
            page.fill('[name=code]', a.code)
        page.fill('[name=password]', pw)
        if page.query_selector('[name=password2]'):
            page.fill('[name=password2]', pw)
        page.click('button[type=submit]')
        page.wait_for_selector('.secret')
        sec = page.inner_text('.secret').replace(' ', '').strip()
        env_set('KASSETTE_ADMIN_TOTP_' + hostkey(a.url), sec)
        if a.shots:
            page.screenshot(path=os.path.join(a.shots, 'setup-2-totp.png'))
        page.fill('[name=totp]', totp(sec))
        page.click('button[type=submit]')
        page.wait_for_selector('#nav a', timeout=20000)
        print('administrateur créé, TOTP enregistré dans .local/secrets.env')
        b.close()


def cmd_create(a):
    with sync_playwright() as p:
        b, ctx = browser(p, 'light')
        page = ctx.new_page()
        login(page, a.url)
        page.goto(a.url + '#/libraries')
        page.click('text=New library')
        page.wait_for_selector('#modal form')
        f = '#modal form '
        page.fill(f + '[name=name]', a.name)
        page.select_option(f + '[name=profile]', a.profile)
        page.select_option(f + '[name=generation]', a.generation)
        for k, v in (('drives', a.drives), ('slots', a.slots), ('cartridges', a.cartridges), ('capacity_mb', a.capacity),
                     ('map_slots', a.map_slots), ('cleaning', a.cleaning)):
            page.fill(f + f'[name={k}]', str(v))
        page.fill(f + '[name=barcode_prefix]', a.prefix)
        page.fill(f + '[name=barcode_start]', str(a.start))
        for iqn in a.iqn:
            page.click('text=Add an initiator')
            page.locator(f + '[name=iqn]').last.fill(iqn)
        if a.shots:
            page.screenshot(path=os.path.join(a.shots, f'creation-{a.name}.png'))
        page.click(f + 'button[type=submit]')
        page.wait_for_selector('text=New CHAP secrets', timeout=180000)
        rows = page.query_selector_all('#modal table tr')[1:]
        for r in rows:
            cells = [c.inner_text().strip() for c in r.query_selector_all('td')]
            key = 'KASSETTE_CHAP_' + re.sub(r'[^A-Za-z0-9]', '_', a.name + '_' + cells[0])
            env_set(key, cells[1] + ':' + cells[2])
            print('CHAP', cells[0], '->', cells[1], '(secret dans .local/secrets.env)')
        if a.shots:
            page.screenshot(path=os.path.join(a.shots, f'creation-{a.name}-chap.png'))
        b.close()


def cmd_map(a):
    with sync_playwright() as p:
        b, ctx = browser(p, 'light')
        page = ctx.new_page()
        login(page, a.url)
        page.goto(f'{a.url}#/library/{a.library}')
        page.wait_for_selector('#robot .robot')
        page.click('text=Insert through I/E' if a.insert else 'text=Remove from I/E')
        if a.insert:
            page.fill('#modal [name=barcode]', a.insert)
        elif a.remove:
            page.fill('#modal [name=barcode]', a.remove)
        page.click('#modal button[type=submit]')
        page.wait_for_selector('.toast:not([hidden])', timeout=60000)
        print(page.inner_text('.toast'))
        time.sleep(4)
        if a.shots:
            page.screenshot(path=os.path.join(a.shots, f'map-{a.insert or "retrait"}.png'), full_page=True)
        b.close()


COMBOS = (('dark', 'fr-FR', 'fr'), ('light', 'fr-FR', 'fr'), ('dark', 'en-US', 'en'), ('light', 'en-US', 'en'))


def cmd_shots(a):
    """Captures des pages en sombre et clair, français et anglais (thème « Auto » : celui du système émulé)."""
    os.makedirs(a.out, exist_ok=True)
    with sync_playwright() as p:
        for scheme, locale, lang in COMBOS:
            b, ctx = browser(p, scheme, locale)
            page = ctx.new_page()
            page.goto(a.url)
            page.wait_for_selector('form', timeout=20000)
            time.sleep(1)
            first = 'installation' if page.query_selector('[name=code]') else 'connexion'
            page.screenshot(path=os.path.join(a.out, f'{a.prefix}{first}-{lang}-{scheme}.png'))
            if first == 'installation' or a.only_login:
                b.close()
                continue
            login(page, a.url)
            pages = [('tableau-de-bord', '#/'), ('bibliotheques', '#/libraries'), ('journal', '#/journal'),
                     ('configuration', '#/config'), ('systeme', '#/system'), ('ports', '#/ports'), ('a-propos', '#/about')]
            if a.library:
                pages.insert(1, ('robot', f'#/library/{a.library}'))
            for name, h in pages:
                page.goto(a.url + h)
                page.reload()
                page.wait_for_load_state('networkidle')
                time.sleep(2.5)
                page.screenshot(path=os.path.join(a.out, f'{a.prefix}{name}-{lang}-{scheme}.png'), full_page=True)
            b.close()
    print('captures dans', a.out)


def cmd_theme_check(a):
    """Contrôle du thème et de la langue dans un vrai navigateur : thème posé avant le premier affichage, suivi en
    direct du système en Auto, choix Clair / Sombre mémorisé, langue du navigateur puis choix mémorisé, erreurs de
    l'API dans la langue choisie."""
    res = []
    def ok(cond, what):
        res.append(('OK ' if cond else 'ÉCHEC ') + what)
    with sync_playwright() as p:
        b, ctx = browser(p, 'dark', 'fr-FR')
        ctx.add_init_script("document.addEventListener('readystatechange', () => { if (!window.__t0) "
                            "window.__t0 = document.documentElement.getAttribute('data-theme'); });")
        page = ctx.new_page()
        page.goto(a.url)
        page.wait_for_selector('form', timeout=20000)
        ok(page.evaluate('window.__t0') == 'dark', "thème sombre posé avant l'affichage (système sombre, Auto)")
        ok(page.evaluate("document.documentElement.lang") == 'fr', 'langue du navigateur (fr-FR) à l\'ouverture')
        page.emulate_media(color_scheme='light')
        ok(page.evaluate("document.documentElement.getAttribute('data-theme')") == 'light', 'Auto suit le système en direct')
        page.select_option('#theme', 'dark')
        page.reload(); page.wait_for_selector('form')
        ok(page.evaluate("document.documentElement.getAttribute('data-theme')") == 'dark' and
           page.input_value('#theme') == 'dark', 'choix Sombre mémorisé (système clair)')
        page.select_option('#lang', 'en')
        page.reload(); page.wait_for_selector('form')
        ok(page.evaluate("document.documentElement.lang") == 'en', 'choix de langue mémorisé (EN sur navigateur FR)')
        r = page.evaluate("fetch('/api/v1/auth/login', {method: 'POST', headers: {'Content-Type': 'application/json', "
                          "'X-Kassette-Lang': 'fr'}, body: JSON.stringify({username: 'x', password: 'y', totp: '000000'})})"
                          ".then(r => r.json())")
        ok('refusé' in str(r.get('detail')) or 'échecs' in str(r.get('detail')), f'erreur API en français : {r.get("detail")}')
        b.close()
    print('\n'.join(res))
    sys.exit(0 if all(x.startswith('OK') for x in res) else 1)


def _shot(page, out, name):
    page.screenshot(path=os.path.join(out, name + '.png'), full_page=True)
    print('capture', name)


def _wiz_rest(page, out, lang, scheme, finish):
    """Étapes 4 à 6 de l'assistant (session administrateur ouverte) : Machine, Accès centralisé, Terminé."""
    page.wait_for_selector('.wizard .steps li.on', timeout=20000)
    page.wait_for_selector('[name=hostname]', timeout=20000)
    page.evaluate("document.querySelectorAll('.toast').forEach(t => t.hidden = true)")
    time.sleep(0.4)
    _shot(page, out, f'assistant-4-machine-{lang}-{scheme}')
    page.click('.wizard .actions button.secondary')          # Garder ces valeurs
    page.wait_for_selector('.wizard [name=issuer]', timeout=20000)
    time.sleep(0.4)
    _shot(page, out, f'assistant-5-acces-centralise-{lang}-{scheme}')
    page.click('.wizard .wiz-main > div > .actions button.secondary')    # Passer
    page.wait_for_selector('.wizard dl.kv', timeout=20000)
    time.sleep(0.4)
    _shot(page, out, f'assistant-6-termine-{lang}-{scheme}')
    if finish:
        page.click('.wizard .actions button.btn:not(.secondary)')
        page.wait_for_selector('#nav a', timeout=20000)


def _sign_in(page, url, user, pw, code_key=None):
    page.goto(url)
    page.wait_for_selector('#main form, #nav a', timeout=20000)
    if page.query_selector('#nav a'):
        return
    page.fill('[name=username]', user)
    page.fill('[name=password]', pw)
    page.click('button[type=submit]')
    if code_key:
        page.wait_for_selector('[name=totp]:visible', timeout=10000)
        page.fill('[name=totp]', totp(env()[code_key]))
        page.click('button[type=submit]')


def cmd_acces(a):
    """Parcours d'accès administrateur (règle commune) sur une appliance neuve, captures FR/EN clair/sombre :
    enrol (code d'enrôlement de la console), totp (mot de passe de l'OVF + TOTP coché), password (mot de passe de
    l'OVF, TOTP décoché). Le parcours complet se fait dans la dernière combinaison ; les autres capturent les écrans."""
    e = env()
    pw = e['KASSETTE_OVF_PASSWORD']
    os.makedirs(a.out, exist_ok=True)
    key = 'KASSETTE_ADMIN_TOTP_' + hostkey(a.url)
    with_totp = a.mode == 'totp' or (a.mode == 'enrol' and a.totp_on)
    with sync_playwright() as p:
        last_page = None
        for i, (scheme, locale, lang) in enumerate(COMBOS):
            last = i == len(COMBOS) - 1
            b, ctx = browser(p, scheme, locale)
            page = ctx.new_page()
            page.goto(a.url)
            page.wait_for_selector('#main form', timeout=20000)
            time.sleep(0.5)
            if a.mode == 'enrol':
                _shot(page, a.out, f'assistant-1-code-{lang}-{scheme}')
                page.fill('[name=code]', a.code)
                page.click('button[type=submit]')
                page.wait_for_selector('[name=password2]', timeout=20000)
                page.fill('[name=username]', a.user)
                page.fill('[name=password]', pw)
                page.fill('[name=password2]', pw)
                if not a.totp_on:
                    page.uncheck('[name=totp]')
                time.sleep(0.3)
                _shot(page, a.out, f'assistant-2-compte-{lang}-{scheme}')
                if not last:
                    b.close()
                    continue
                page.click('button[type=submit]')
                if a.totp_on:
                    page.wait_for_selector('.qr svg', timeout=20000)
                    time.sleep(0.3)
                    _shot(page, a.out, f'assistant-3-qr-code-{lang}-{scheme}')
                    sec = page.inner_text('.secret').replace(' ', '').strip()
                    env_set(key, sec)
                    page.fill('[name=totp]', totp(sec))
                    page.click('button[type=submit]')
                print('compte créé par l\'enrôlement :', a.user, '(TOTP)' if a.totp_on else '(sans TOTP)')
            elif a.mode == 'totp':
                page.fill('[name=username]', a.user)
                page.fill('[name=password]', pw)
                _shot(page, a.out, f'assistant-2-compte-ovf-{lang}-{scheme}')
                page.click('button[type=submit]')
                page.wait_for_selector('.qr svg', timeout=20000)
                time.sleep(0.3)
                _shot(page, a.out, f'assistant-3-qr-code-{lang}-{scheme}')
                page.click('details summary')
                _shot(page, a.out, f'assistant-3-qr-code-uri-{lang}-{scheme}')
                if not last:
                    b.close()
                    continue
                sec = page.inner_text('.secret').replace(' ', '').strip()
                env_set(key, sec)
                page.fill('[name=totp]', '000000' if totp(sec) != '000000' else '111111')
                page.click('button[type=submit]')
                page.wait_for_selector('.toast.err:not([hidden])')
                print('code faux :', page.inner_text('.toast'))
                page.fill('[name=totp]', totp(sec))
                page.click('button[type=submit]')
                print('double authentification activée')
            else:   # password : compte de l'OVF sans TOTP
                page.fill('[name=username]', a.user)
                page.fill('[name=password]', pw)
                _shot(page, a.out, f'connexion-{lang}-{scheme}')
                if not last:
                    b.close()
                    continue
                page.click('button[type=submit]')
                print('connexion par mot de passe seul : OK')
            last_page = (b, page)
        # étapes 4 à 6 dans chaque combinaison (l'assistant reste ouvert tant que « Terminé » n'est pas validé)
        for scheme, locale, lang in COMBOS[:-1]:
            b, ctx = browser(p, scheme, locale)
            page = ctx.new_page()
            _sign_in(page, a.url, a.user, pw, key if with_totp else None)
            _wiz_rest(page, a.out, lang, scheme, False)
            b.close()
        b, page = last_page
        _wiz_rest(page, a.out, COMBOS[-1][2], COMBOS[-1][0], True)
        if a.mode == 'password':
            page.wait_for_selector('#modal:not([hidden])', timeout=10000)
            time.sleep(0.5)
            _shot(page, a.out, f'mot-de-passe-ovf-{COMBOS[-1][2]}-{COMBOS[-1][0]}')
            page.click('#modal button.secondary')
        page.wait_for_selector('#main h1', timeout=20000)
        time.sleep(2)
        _shot(page, a.out, f'tableau-de-bord-{COMBOS[-1][2]}-{COMBOS[-1][0]}')
        b.close()
        if with_totp:      # connexion suivante : le code est exigé
            b, ctx = browser(p, 'light', 'fr-FR')
            page = ctx.new_page()
            page.goto(a.url)
            page.wait_for_selector('#main form', timeout=20000)
            page.fill('[name=username]', a.user)
            page.fill('[name=password]', pw)
            page.click('button[type=submit]')
            page.wait_for_selector('[name=totp]:visible', timeout=10000)
            time.sleep(0.4)
            _shot(page, a.out, 'connexion-code-exige-fr-light')
            print('connexion suivante : code exigé :', page.inner_text('.toast'))
            page.fill('[name=totp]', totp(env()[key]))
            page.click('button[type=submit]')
            page.wait_for_selector('#nav a', timeout=20000)
            print('connexion avec code : OK')
            b.close()


ADMIN_PAGES = (('access', 'acces-securite'), ('settings', 'reglages'), ('system', 'systeme'), ('updates', 'mises-a-jour'),
               ('config', 'configuration'), ('alerts', 'alertes'), ('logs', 'journaux'), ('audit', 'journal-audit'),
               ('ports', 'ports'), ('about', 'a-propos'))


def cmd_admin(a):
    """Pages d'administration (socle commun) en FR/EN clair/sombre, menu utilisateur et Mon compte."""
    e = env()
    pw = e['KASSETTE_OVF_PASSWORD']
    key = 'KASSETTE_ADMIN_TOTP_' + hostkey(a.url)
    os.makedirs(a.out, exist_ok=True)
    with sync_playwright() as p:
        for scheme, locale, lang in COMBOS:
            b, ctx = browser(p, scheme, locale)
            page = ctx.new_page()
            _sign_in(page, a.url, a.user, pw, key if a.totp else None)
            page.wait_for_selector('#nav a', timeout=20000)
            for route, name in ADMIN_PAGES:
                page.goto(a.url + '#/' + route)
                page.reload()               # rendu direct de la page demandée (pas de course avec le tableau de bord)
                page.wait_for_selector('#main h1', timeout=20000)
                time.sleep(1.5)
                if page.query_selector('#modal:not([hidden])'):
                    page.click('#modal button.secondary')
                _shot(page, a.out, f'{name}-{lang}-{scheme}')
            page.click('#userbtn')
            time.sleep(0.4)
            _shot(page, a.out, f'menu-utilisateur-{lang}-{scheme}')
            page.click('#userpop .mi')
            page.wait_for_selector('#modal:not([hidden])')
            time.sleep(0.4)
            _shot(page, a.out, f'mon-compte-{lang}-{scheme}')
            b.close()


def main():
    ap = argparse.ArgumentParser()
    s = ap.add_subparsers(dest='cmd', required=True)
    x = s.add_parser('setup'); x.add_argument('url'); x.add_argument('--code', default=''); x.add_argument('--shots')
    x = s.add_parser('create-library'); x.add_argument('url'); x.add_argument('--name', required=True)
    x.add_argument('--iqn', action='append', default=[]); x.add_argument('--profile', default='ibm')
    x.add_argument('--generation', default='LTO9'); x.add_argument('--drives', type=int, default=2)
    x.add_argument('--slots', type=int, default=24); x.add_argument('--map-slots', type=int, default=4)
    x.add_argument('--cartridges', type=int, default=10); x.add_argument('--cleaning', type=int, default=1)
    x.add_argument('--prefix', default='KAS'); x.add_argument('--start', type=int, default=1)
    x.add_argument('--capacity', type=int, default=51200); x.add_argument('--shots')
    x = s.add_parser('shots'); x.add_argument('url'); x.add_argument('out'); x.add_argument('--prefix', default='')
    x.add_argument('--library', type=int); x.add_argument('--only-login', action='store_true')
    x = s.add_parser('theme-check'); x.add_argument('url')
    x = s.add_parser('acces'); x.add_argument('url'); x.add_argument('out')
    x.add_argument('--mode', choices=['password', 'totp', 'enrol'], required=True)
    x.add_argument('--user', default='kassette-admin'); x.add_argument('--code', default='')
    x.add_argument('--totp-on', action='store_true')
    x = s.add_parser('admin'); x.add_argument('url'); x.add_argument('out'); x.add_argument('--user', default='kassette-admin')
    x.add_argument('--totp', action='store_true')
    x = s.add_parser('map'); x.add_argument('url'); x.add_argument('--library', type=int, required=True)
    x.add_argument('--insert'); x.add_argument('--remove', nargs='?', const=''); x.add_argument('--shots')
    a = ap.parse_args()
    a.url = a.url.rstrip('/') + '/'
    {'setup': cmd_setup, 'create-library': cmd_create, 'shots': cmd_shots, 'map': cmd_map, 'theme-check': cmd_theme_check,
     'acces': cmd_acces, 'admin': cmd_admin}[a.cmd](a)


if __name__ == '__main__':
    main()
