#!/usr/bin/env python3
"""Mesure du premier démarrage d'une appliance : délai entre la réponse de l'interface (/api/setup) et la
bibliothèque prête (inventaire lu et export iSCSI actif). Usage : tools/measure-firstboot.py URL ID_BIBLIOTHEQUE
Compte administrateur et TOTP lus comme tools/ui.py (.local/secrets.env)."""
import importlib.util
import json
import os
import ssl
import sys
import time
import urllib.request

ICI = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('ui', os.path.join(ICI, 'ui.py'))
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)
from playwright.sync_api import sync_playwright  # noqa: E402

url, lib = sys.argv[1], int(sys.argv[2])
ctx_ssl = ssl.create_default_context()
ctx_ssl.check_hostname = False
ctx_ssl.verify_mode = ssl.CERT_NONE
t0 = time.time()
while True:
    try:
        urllib.request.urlopen(url + '/api/setup', context=ctx_ssl, timeout=3).read()
        break
    except Exception:
        time.sleep(1)
t_ui = time.time()
print(time.strftime('%H:%M:%S'), 'interface prête', flush=True)
with sync_playwright() as p:
    b, ctx = ui.browser(p)
    pg = ctx.new_page()
    ui.login(pg, url)
    last = None
    while True:
        r = json.loads(pg.evaluate("u => fetch(u).then(r => r.text())", f'/api/libraries/{lib}/live'))
        st = r.get('live', r)
        units = st.get('units', {})
        export = r.get('export') or {}
        etat = (tuple(sorted(units.items())), st.get('fabrics_unit'), bool(st.get('inventory')), bool(export))
        if etat != last:
            print(time.strftime('%H:%M:%S'), f'+{time.time() - t_ui:.0f} s', json.dumps(units), st.get('fabrics_unit'),
                  'inventaire' if etat[2] else '-', 'export' if etat[3] else '-', flush=True)
            last = etat
        if etat[2] and etat[3] and etat[1] in ('exited', 'running') and all(v == 'running' for v in units.values()):
            break
        time.sleep(2)
    b.close()
print(f'bibliothèque prête {time.time() - t_ui:.0f} s après l\'interface')
