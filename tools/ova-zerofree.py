#!/usr/bin/env python3
"""Remise à zéro hors ligne (sans root) de l'espace libre du disque système d'une OVA kassette exportée.

Les fichiers effacés par `kassette-ctl seal` (journaux, baux DHCP, resolv.conf) restent lisibles dans les blocs
libres du disque exporté. Ce script fait l'équivalent de zerofree, la VM éteinte et le disque hors de toute VM :
- disque 0 de l'OVA converti en image brute ;
- systèmes de fichiers ext4 de /boot (partition 2) et du LV root (kassette-vg) : chaque bloc libre du bitmap
  (dumpe2fs, blocs réservés compris) est remis à zéro (trou dans l'image brute) ;
- LV swap_1 remis à zéro au-delà de son en-tête (page 0) ;
- e2fsck -fn sur les deux systèmes de fichiers ;
- image reconvertie en VMDK streamOptimized, taille du fichier dans l'OVF, manifeste .mf, archive OVA (OVF en
  premier, membres uid/gid 0).

Usage : tools/ova-zerofree.py <entrée.ova> <sortie.ova>    (dossier de travail : build/, disque brut de 16 Gio creux)
Outils : qemu-img, sfdisk, dumpe2fs, e2fsck, fallocate.
"""
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile

ICI = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(os.path.dirname(ICI), 'build')
SBIN = ['/usr/sbin', '/sbin']
os.environ['PATH'] = os.environ.get('PATH', '') + ':' + ':'.join(SBIN)


def run(*cmd, **kw):
    return subprocess.run(cmd, check=True, text=True, capture_output=True, **kw).stdout


def lvm_lvs(img, debut):
    """LV linéaires d'une partition LVM2 : {nom: (décalage en octets dans l'image, taille)} (métadonnées courantes)."""
    base = debut * 512
    with open(img, 'rb') as f:
        f.seek(base + 512)
        if f.read(8) != b'LABELONE':
            sys.exit('pas de label LVM2')
        f.seek(base + 4096)
        h = f.read(512)
        if h[4:20] != b' LVM2 x[5A%r0N*>':
            sys.exit('en-tête de métadonnées LVM2 introuvable')
        off, taille_m, _, _ = struct.unpack('<QQII', h[40:64])
        f.seek(base + 4096 + off)
        texte = f.read(taille_m).decode('utf-8')
    ext = int(re.search(r'^extent_size = (\d+)', texte, re.M).group(1))
    pe_start = int(re.search(r'^pe_start = (\d+)', texte, re.M).group(1))
    lvs = texte.split('\nlogical_volumes {', 1)[1]
    res = {}
    for nom in ('root', 'swap_1'):
        m = re.search(r'\n%s \{\n(.*?)\n\}\n(?=\n|\})' % re.escape(nom), lvs, re.S)
        if not m:
            sys.exit(f'LV {nom} introuvable')
        b = m.group(1)
        if re.search(r'segment_count = (\d+)', b).group(1) != '1' or 'stripe_count = 1' not in b:
            sys.exit(f'LV {nom} : segment non linéaire')
        n = int(re.search(r'extent_count = (\d+)', b).group(1))
        pv0 = int(re.search(r'stripes = \[\n"pv0", (\d+)', b).group(1))
        res[nom] = (base + (pe_start + pv0 * ext) * 512, n * ext * 512)
    return res


def extraire(img, off, taille, dst):
    """Copie creuse d'une zone de l'image (pour dumpe2fs / e2fsck, qui lisent un fichier)."""
    z = bytes(4 << 20)
    with open(img, 'rb') as f, open(dst, 'wb') as o:
        f.seek(off)
        reste = taille
        while reste:
            d = f.read(min(len(z), reste))
            reste -= len(d)
            if d == z[:len(d)]:
                o.seek(len(d), 1)
            else:
                o.write(d)
        o.truncate(taille)


def trou(img, off, longueur):
    if longueur > 0:
        run('fallocate', '--punch-hole', '--keep-size', '-o', str(off), '-l', str(longueur), img)


def zero_ext4(img, off, taille, tmp, nom):
    extraire(img, off, taille, tmp)
    sortie = run('dumpe2fs', tmp)
    bs = int(re.search(r'^Block size:\s+(\d+)', sortie, re.M).group(1))
    n = 0
    for ligne in re.findall(r'^\s+Free blocks: (.*)$', sortie, re.M):
        for r in filter(None, (x.strip() for x in ligne.split(','))):
            a, _, b = r.partition('-')
            a = int(a)
            b = int(b) if b else a
            trou(img, off + a * bs, (b - a + 1) * bs)
            n += b - a + 1
    extraire(img, off, taille, tmp)
    r = subprocess.run(['e2fsck', '-fn', tmp], text=True, capture_output=True)
    os.unlink(tmp)
    if r.returncode != 0:
        sys.exit(f'{nom} : e2fsck -fn en échec\n{r.stdout}{r.stderr}')
    print(f'{nom} : {n} blocs libres de {bs} o remis à zéro, e2fsck propre')


def main():
    entree, sortie = sys.argv[1], sys.argv[2]
    os.makedirs(BUILD, exist_ok=True)
    w = tempfile.mkdtemp(prefix='zerofree.', dir=BUILD)
    try:
        with tarfile.open(entree) as t:
            membres = [m.name for m in t.getmembers()]
            t.extractall(w, filter='data')
        ovf = next(m for m in membres if m.endswith('.ovf'))
        mf = next(m for m in membres if m.endswith('.mf'))
        d0 = next(m for m in membres if m.endswith('-disk-0.vmdk'))
        raw = os.path.join(w, 'd0.raw')
        run('qemu-img', 'convert', '-O', 'raw', os.path.join(w, d0), raw)
        parts = json.loads(run('sfdisk', '-J', raw))['partitiontable']['partitions']
        if len(parts) != 3:
            sys.exit(f'{len(parts)} partitions au lieu de 3 (EFI, /boot, LVM)')
        p2 = parts[1]
        zero_ext4(raw, p2['start'] * 512, p2['size'] * 512, os.path.join(w, 'fs.img'), '/boot')
        lvs = lvm_lvs(raw, parts[2]['start'])
        off, taille = lvs['root']
        zero_ext4(raw, off, taille, os.path.join(w, 'fs.img'), 'LV root')
        off, taille = lvs['swap_1']
        trou(raw, off + 4096, taille - 4096)
        print('LV swap_1 : remis à zéro après l\'en-tête')
        nouveau = os.path.join(w, d0 + '.new')
        run('qemu-img', 'convert', '-O', 'vmdk', '-o', 'subformat=streamOptimized', raw, nouveau)
        os.unlink(raw)
        os.replace(nouveau, os.path.join(w, d0))
        p = os.path.join(w, ovf)
        txt = open(p, encoding='utf-8').read()
        txt, k = re.subn(r'(<File ovf:href="%s" ovf:id="[^"]+" ovf:size=")\d+(")' % re.escape(d0),
                         r'\g<1>%d\g<2>' % os.path.getsize(os.path.join(w, d0)), txt)
        if k != 1:
            sys.exit('OVF : élément File du disque 0 introuvable')
        open(p, 'w', encoding='utf-8').write(txt)
        with open(os.path.join(w, mf), 'w') as m:
            for nom in [x for x in membres if x != mf]:
                h = hashlib.sha256()
                with open(os.path.join(w, nom), 'rb') as f:
                    for b in iter(lambda: f.read(8 << 20), b''):
                        h.update(b)
                m.write(f'SHA256({nom})= {h.hexdigest()}\n')

        def neutre(ti):
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = ''
            ti.mode = 0o644
            return ti
        tmp_ova = sortie + '.part'
        with tarfile.open(tmp_ova, 'w', format=tarfile.USTAR_FORMAT) as t:   # OVF en premier, puis .mf
            for nom in [ovf, mf] + [x for x in membres if x not in (ovf, mf)]:
                t.add(os.path.join(w, nom), arcname=nom, filter=neutre)
        os.replace(tmp_ova, sortie)
        print(f'OVA : {sortie} ({os.path.getsize(sortie) >> 20} Mio)')
    finally:
        shutil.rmtree(w, ignore_errors=True)


if __name__ == '__main__':
    main()
