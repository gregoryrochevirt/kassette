#!/usr/bin/env python3
"""Exécute un script PowerShell sur la VM Windows de test par WinRM (HTTP 5985, NTLM chiffré).
Compte Administrateur (Windows en français ; KASSETTE_WIN_USER pour un autre nom), mot de passe : KASSETTE_WIN_PASSWORD dans .local/secrets.env (non versionné).

  tools/win/winrm-run.py <hôte> -c '<commande>'      commande en ligne
  tools/win/winrm-run.py <hôte> -f script.ps1         fichier local
"""
import argparse
import os
import sys

import winrm

RACINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))


def secret(k):
    for l in open(os.path.join(RACINE, '.local', 'secrets.env')):
        if l.startswith(k + '='):
            return l.rstrip('\n').split('=', 1)[1]
    sys.exit(f'{k} absent de .local/secrets.env')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('host')
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('-c')
    g.add_argument('-f')
    g.add_argument('--upload', nargs=2, metavar=('LOCAL', 'DISTANT'),
                   help='copie un fichier local vers la VM (morceaux base64 : limite de longueur de commande)')
    a = ap.parse_args()
    s = winrm.Session(f'http://{a.host}:5985/wsman', auth=(os.environ.get('KASSETTE_WIN_USER', 'Administrateur'), secret('KASSETTE_WIN_PASSWORD')),
                      transport='ntlm', message_encryption='always', operation_timeout_sec=600,
                      read_timeout_sec=660)
    if a.upload:
        import base64
        import hashlib
        data = open(a.upload[0], 'rb').read()
        dst = a.upload[1].replace("'", "''")
        b64 = base64.b64encode(data).decode()
        s.run_ps(f"Set-Content -LiteralPath '{dst}.b64' -Value '' -NoNewline")
        for i in range(0, len(b64), 1500):
            r = s.run_ps(f"Add-Content -LiteralPath '{dst}.b64' -Value '{b64[i:i + 1500]}' -NoNewline")
            if r.status_code:
                sys.exit(r.std_err.decode('utf-8', 'replace'))
        r = s.run_ps(f"[IO.File]::WriteAllBytes('{dst}', [Convert]::FromBase64String((Get-Content -LiteralPath '{dst}.b64' -Raw))); "
                     f"Remove-Item -LiteralPath '{dst}.b64'; (Get-FileHash -LiteralPath '{dst}').Hash")
        h = r.std_out.decode().strip().lower()
        ok = h == hashlib.sha256(data).hexdigest()
        print(f"{a.upload[1]} : {len(data)} octets, SHA-256 {'identique' if ok else 'DIFFÉRENT'}")
        sys.exit(0 if ok else 1)
    script = a.c if a.c else open(a.f, encoding='utf-8').read()
    r = s.run_ps(script)
    sys.stdout.write(r.std_out.decode('utf-8', 'replace'))
    if r.std_err:
        err = r.std_err.decode('utf-8', 'replace')
        if '<Objs' in err:   # flux CLIXML : ne garder que les messages d'erreur
            import re
            err = '\n'.join(re.findall(r'<S S="Error">(.*?)</S>', err)).replace('_x000D__x000A_', '\n')
        if err.strip():
            sys.stderr.write(err + '\n')
    sys.exit(r.status_code)


if __name__ == '__main__':
    main()
