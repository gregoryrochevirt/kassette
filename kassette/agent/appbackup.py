"""Sauvegarde de l'application, partie root du moteur : copie des fichiers de mhVTL et, en option, des données des
cartouches vers le dossier de travail préparé par l'API ; remise en place à la restauration.

L'API (utilisateur kassette) prépare le contenu du fichier .kbak dans un dossier de /var/lib/kassette/appbackup ;
le moteur n'y lit et n'y écrit que sous ce dossier (chemin résolu, sans lien symbolique), et les fichiers qu'il y
dépose appartiennent à l'utilisateur kassette (mode 0600) pour être archivés par l'API.

Contenu ajouté par le moteur :
  mhvtl/<fichier>                 device.conf, mhvtl.conf, fabrics.conf, library_contents.<id>[.persist] de /etc/mhvtl
                                  (copie de contrôle : la restauration les régénère depuis la configuration) ;
  cartridges/<id>/<code-barres>/… données des cartouches (option « inclure les données des cartouches »).
"""
from __future__ import annotations

import os
import pwd
import re
import shutil

from ..model import BARCODE_RE, Config
from . import ops
from .ops import OpError, run

BASE = os.environ.get('KASSETTE_APPBACKUP_DIR', '/var/lib/kassette/appbackup')
MHVTL_RE = re.compile(r'^(device\.conf|mhvtl\.conf|fabrics\.conf|library_contents\.[1-9]0(\.persist)?)$')


def _owner() -> tuple[int, int]:
    try:
        p = pwd.getpwnam('kassette')
        return p.pw_uid, p.pw_gid
    except KeyError:              # essais hors appliance
        return os.getuid(), os.getgid()


def _dossier(dossier: str) -> str:
    """Dossier de travail : sous BASE, existant, sans lien symbolique sur le chemin."""
    if not isinstance(dossier, str) or '\0' in dossier:
        raise OpError('invalid work folder')
    base = os.path.realpath(BASE)
    reel = os.path.realpath(dossier)
    if reel != os.path.abspath(dossier) or not reel.startswith(base + os.sep) or not os.path.isdir(reel):
        raise OpError('invalid work folder')
    return reel


def _copier(src: str, dst: str, uid: int, gid: int) -> int:
    os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
    shutil.copyfile(src, dst, follow_symlinks=False)
    os.chmod(dst, 0o600)
    os.chown(dst, uid, gid)
    return os.path.getsize(dst)


def _chown_arbre(racine: str, uid: int, gid: int):
    for r, ds, fs in os.walk(racine):
        os.chown(r, uid, gid)
        for n in ds + fs:
            os.chown(os.path.join(r, n), uid, gid, follow_symlinks=False)


def appbackup_export(dossier: str, cartridges: bool = False, libraries: list[int] | None = None) -> dict:
    """Copie /etc/mhvtl (fichiers de kassette) et, si cartridges, les cartouches des bibliothèques données."""
    d = _dossier(dossier)
    uid, gid = _owner()
    rep = {'mhvtl': [], 'cartridges': 0, 'cartridge_bytes': 0}
    if os.path.isdir(ops.ETC):
        for n in sorted(os.listdir(ops.ETC)):
            p = os.path.join(ops.ETC, n)
            if MHVTL_RE.match(n) and os.path.isfile(p) and not os.path.islink(p):
                _copier(p, os.path.join(d, 'mhvtl', n), uid, gid)
                rep['mhvtl'].append(n)
    if cartridges:
        for lid in sorted({int(x) for x in (libraries or [])}):
            if not 10 <= lid <= 90 or lid % 10:
                raise OpError('identifier out of bounds')
            src = os.path.join(ops.HOME, str(lid))
            if not os.path.isdir(src):
                continue
            for bc in sorted(os.listdir(src)):
                pb = os.path.join(src, bc)
                if not re.fullmatch(BARCODE_RE, bc) or not os.path.isdir(pb) or os.path.islink(pb):
                    continue
                for n in sorted(os.listdir(pb)):
                    pf = os.path.join(pb, n)
                    if os.path.isfile(pf) and not os.path.islink(pf):
                        rep['cartridge_bytes'] += _copier(pf, os.path.join(d, 'cartridges', str(lid), bc, n), uid, gid)
                rep['cartridges'] += 1
        if os.path.isdir(os.path.join(d, 'cartridges')):
            _chown_arbre(os.path.join(d, 'cartridges'), uid, gid)
    _chown_arbre(d, uid, gid)
    return rep


def _cartouches_restaurees(d: str, cfg: Config) -> dict:
    """Remet les cartouches présentes dans la sauvegarde (données comprises) à leur place."""
    src = os.path.join(d, 'cartridges')
    rep = {'cartridges': 0, 'cartridge_bytes': 0}
    if not os.path.isdir(src):
        return rep
    ids = {lib.id for lib in cfg.libraries}
    for n in sorted(os.listdir(src)):
        if not n.isdigit() or int(n) not in ids:
            continue
        for bc in sorted(os.listdir(os.path.join(src, n))):
            pb = os.path.join(src, n, bc)
            if not re.fullmatch(BARCODE_RE, bc) or not os.path.isdir(pb) or os.path.islink(pb):
                continue
            cible = os.path.join(ops.HOME, n, bc)
            os.makedirs(os.path.dirname(cible), mode=0o755, exist_ok=True)
            if os.path.isdir(cible):
                shutil.rmtree(cible)
            os.makedirs(cible, mode=0o755)
            for f in sorted(os.listdir(pb)):
                pf = os.path.join(pb, f)
                if os.path.isfile(pf) and not os.path.islink(pf):
                    shutil.copyfile(pf, os.path.join(cible, f), follow_symlinks=False)
                    os.chmod(os.path.join(cible, f), 0o644)
                    if os.geteuid() == 0:
                        os.chown(os.path.join(cible, f), 0, 0)
                    rep['cartridge_bytes'] += os.path.getsize(pf)
            rep['cartridges'] += 1
    return rep


def appbackup_restore(dossier: str | None, config: dict, chap: dict) -> dict:
    """Restauration de la bandothèque : services mhVTL arrêtés, cartouches de la sauvegarde remises (si elle porte
    leurs données), fichiers de mhVTL régénérés depuis la configuration restaurée (état enregistré .persist retiré :
    les emplacements de la configuration font foi), cartouches absentes créées vides avec leur code-barres, puis
    bibliothèques et export iSCSI redémarrés (mêmes numéros de série, IQN et secrets CHAP)."""
    cfg = ops._cfg(config)
    d = _dossier(dossier) if dossier else None
    run(['systemctl', 'stop', 'mhvtl-fabrics.service'], timeout=180, check=False)
    run(['systemctl', 'stop', 'mhvtl.target'], timeout=180, check=False)
    rep = _cartouches_restaurees(d, cfg) if d else {'cartridges': 0, 'cartridge_bytes': 0}
    # fichiers actuels écartés : apply() réécrit tout et voit chaque bibliothèque comme modifiée
    if os.path.isdir(ops.ETC):
        for n in os.listdir(ops.ETC):
            if n.startswith('library_contents.') or n == 'device.conf':
                os.unlink(os.path.join(ops.ETC, n))
    ops._write(os.path.join(ops.ETC, 'device.conf'), 'VERSION: 5\n\n')
    rep['apply'] = ops.apply(cfg.model_dump(mode='json'), chap, force=True, start=True)
    rep['running'] = ops.ensure_running()
    return rep


def appbackup_restart_api() -> dict:
    """Redémarrage différé de l'interface (certificat HTTPS restauré) : la réponse HTTP part avant."""
    from .admin import _restart_api
    _restart_api()
    return {'restart': True}
