#!/usr/bin/env python3
"""Contrôle des traductions de kassette (anglais / français). Code retour 1 s'il reste un défaut.

1. Interface : chaque clé appelée (t('…'), data-i18n, data-i18n-aria) existe dans i18n.js, avec un texte anglais
   et un texte français non vides et les mêmes paramètres {x} ; aucune clé inutilisée.
2. Interface : aucun texte en dur (littéral de plusieurs mots hors t()) dans app.js et robot.js, sauf noms
   techniques listés dans tools/i18n-allow.json.
3. index.html : aucun texte visible sans data-i18n (hors marque et codes de langue).
4. Schémas générés (schema.js, docs/kassette-schemas.html) : chaque texte porte data-fr et data-en, ou data-k
   (valeur réelle posée par l'interface).
5. API : chaque message d'erreur du code Python (raise …Error('…'), HTTPException(code, '…')) a une traduction
   française dans kassette/messages.py.

Usage : python3 tools/i18n-check.py
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
STATIC = RACINE / 'kassette' / 'api' / 'static'
sys.path.insert(0, str(RACINE))
ALLOW = set(json.loads((RACINE / 'tools' / 'i18n-allow.json').read_text(encoding='utf-8')))
defauts: list[str] = []


def dico() -> dict[str, tuple[str, str]]:
    src = (STATIC / 'i18n.js').read_text(encoding='utf-8')
    corps = src[src.index('const D = {'):src.index('};', src.index('const D = {'))]
    lit = r"'((?:[^'\\]|\\.)*)'"
    return {m.group(1): (m.group(2), m.group(3)) for m in re.finditer(r'(\w+): \[' + lit + r', ' + lit + r'\]', corps)}


def params(s: str) -> set[str]:
    return set(re.findall(r'\{(\w+)\}', s))


def controle_cles():
    d = dico()
    js = {n: (STATIC / n).read_text(encoding='utf-8') for n in ('app.js', 'robot.js')}
    html = (STATIC / 'index.html').read_text(encoding='utf-8')
    utilisees = set()
    for n, src in js.items():
        utilisees |= set(re.findall(r"\bt\('(\w+)'(?! \+)", src))
        # clés passées par une liste : ['date', 'user'].map(k => t(k))
        utilisees |= {s for s, _ in litteraux(src) if s in d}
        # clés composées : t('type_' + x), t('section_' + s), t('change_' + c)
        for pref in re.findall(r"\bt\('(\w+_)' \+", src):
            utilisees |= {k for k in d if k.startswith(pref)}
    utilisees |= set(re.findall(r'data-i18n(?:-aria)?="(\w+)"', html))
    for k in sorted(utilisees - set(d)):
        defauts.append(f'clé absente de i18n.js : {k}')
    for k, (en, fr) in d.items():
        if not en.strip() or not fr.strip():
            defauts.append(f'traduction vide : {k}')
        if params(en) != params(fr):
            defauts.append(f'paramètres différents en / fr : {k}')
    for k in sorted(set(d) - utilisees):
        defauts.append(f'clé inutilisée : {k}')


def litteraux(src: str):
    """Littéraux '…' d'un source JS hors commentaires (les sources de kassette n'utilisent que des apostrophes)."""
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    src = re.sub(r'(?m)^\s*//.*$', '', src)
    for m in re.finditer(r"'((?:[^'\\\n]|\\.)*)'", src):
        avant = src[max(0, m.start() - 3):m.start()]
        yield m.group(1), avant


def controle_textes_en_dur():
    for n in ('app.js', 'robot.js'):
        for s, avant in litteraux((STATIC / n).read_text(encoding='utf-8')):
            if avant.endswith('t(') or s in ALLOW:
                continue
            if s.startswith('<') and not re.search(r'>[^<]*[A-Za-zÀ-ÿ]{2,}[^<]*<', s):
                continue   # gabarit HTML sans texte
            mots = re.findall(r'[A-Za-zÀ-ÿ]{2,}', s)
            if len(mots) >= 2 and ' ' in s.strip() and not re.match(r'^[\w\-. #\[\]=":>*(),]+$', s) or \
                    re.search(r'[À-ÿ]', s):
                defauts.append(f'texte en dur dans {n} : {s!r}')


def controle_html():
    html = (STATIC / 'index.html').read_text(encoding='utf-8')
    corps = html[html.index('<body'):]
    for m in re.finditer(r'>([^<>]+)<', corps):
        t = m.group(1).strip()
        if t and t not in ('kassette', 'EN', 'FR'):
            defauts.append(f'texte sans data-i18n dans index.html : {t!r}')


def controle_schemas():
    # la section Ports (ports-data.js, docs/ports.html) a ses textes FR / EN par langue : contrôlée par tools/docs/test_ports_schemas.py
    for p in (STATIC / 'schema.js', RACINE / 'docs' / 'kassette-schemas.html'):
        src = p.read_text(encoding='utf-8').replace('\\"', '"')
        for m in re.finditer(r'<(text|tspan|h2|span|option)\b([^>]*)>([^<]*)<', src):
            attrs, texte = m.group(2), m.group(3).strip()
            if not re.search(r'[A-Za-zÀ-ÿ]{2,}', texte) or texte in ('kassette', 'English', 'Français'):
                continue
            if 'data-k=' in attrs:
                continue
            if 'data-fr=' not in attrs or 'data-en=' not in attrs:
                defauts.append(f'texte de schéma sans data-fr / data-en ({p.name}) : {texte!r}')


def messages_python():
    for f in sorted((RACINE / 'kassette').rglob('*.py')):
        arbre = ast.parse(f.read_text(encoding='utf-8'))
        for n in ast.walk(arbre):
            if not isinstance(n, ast.Call):
                continue
            nom = n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, 'attr', '')
            if not (nom.endswith('Error') or nom == 'HTTPException'):
                continue
            args = [a for a in n.args if not (isinstance(a, ast.Constant) and isinstance(a.value, int))]
            if not args:
                continue
            a = args[0]
            if isinstance(a, ast.Constant) and isinstance(a.value, str):
                yield f, n.lineno, a.value
            elif isinstance(a, ast.JoinedStr):   # f-string : chaque {…} remplacé par une valeur témoin
                yield f, n.lineno, ''.join(v.value if isinstance(v, ast.Constant) else '1' for v in a.values)
            elif isinstance(a, ast.BinOp):       # 'a (' + x + ') b'
                parts = []
                def plat(x):
                    if isinstance(x, ast.BinOp):
                        plat(x.left); plat(x.right)
                    elif isinstance(x, ast.Constant) and isinstance(x.value, str):
                        parts.append(x.value)
                    else:
                        parts.append('1')
                plat(a)
                yield f, n.lineno, ''.join(parts)


def controle_api():
    from kassette import messages
    for f, ligne, msg in messages_python():
        if not re.search(r'[A-Za-z]{3,}', msg) or msg in ALLOW:
            continue
        if re.search(r'[À-ÿ]', msg):
            defauts.append(f'message en français dans le code ({f.relative_to(RACINE)}:{ligne}) : {msg!r}')
        elif messages.to_fr(msg) == msg:
            defauts.append(f'message sans traduction française ({f.relative_to(RACINE)}:{ligne}) : {msg!r}')


def main():
    controle_cles()
    controle_textes_en_dur()
    controle_html()
    controle_schemas()
    controle_api()
    for d in defauts:
        print(d)
    print(f'{len(defauts)} défaut(s)')
    sys.exit(1 if defauts else 0)


if __name__ == '__main__':
    main()
