# Licences : kassette (AGPL-3.0-or-later) et mhVTL (GPL-2.0)

## Ce qui est livré

| Composant | Licence | Rôle | Paquet |
|---|---|---|---|
| kassette (moteur, API, interface, outils) | AGPL-3.0-or-later | pilote l'émulation, interface web | `kassette` |
| mhVTL 1.8.0 (`vtllibrary`, `vtltape`, `mktape`, `vtlcmd`, `mhvtl_tcmu_handler`, `mhvtl-fabrics`) | GPL-2.0 (seule, sans « or later ») | émulation SCSI des changeurs et lecteurs | `mhvtl`, `mhvtl-tcmu` |
| Debian 13 (noyau, LIO, libtcmu, Python, FastAPI…) | licences Debian | système | paquets Debian |

## Compatibilité

La GPL-2.0-only et l'AGPL-3.0 ne sont pas compatibles entre elles pour un **programme unique** (code lié ou combiné).
kassette n'est pas dans ce cas :

- kassette ne lie aucun code de mhVTL (pas de bibliothèque partagée, pas d'import, pas de copie de source) ;
- il communique avec mhVTL comme un administrateur le ferait : fichiers de configuration (`device.conf`,
  `library_contents.*`, `fabrics.conf`), lignes de commande (`mktape`, `vtlcmd`, `mhvtl-fabrics`), unités systemd,
  journal ;
- les deux logiciels sont des paquets séparés, chacun avec son fichier `copyright`.

La FAQ GPL de la FSF classe cette situation en **agrégat** (« mere aggregation ») : des programmes distincts sur le
même support, qui communiquent par des mécanismes ordinaires entre programmes (fichiers, commandes, sockets). La GPL de
mhVTL s'applique à mhVTL seul, l'AGPL de kassette à kassette seul. Sources : FAQ GPL, questions « MereAggregation » et
« GPLPlugins » (gnu.org/licenses/gpl-faq.html).

## Obligations remplies à la distribution de l'OVA

1. **Source de mhVTL (GPL-2.0, section 3 a)** : l'archive complète de la version embarquée est livrée dans l'appliance,
   `/usr/share/kassette/sources/mhvtl-1.8.0-<révision>.tar.gz` (copie du dépôt amont à la révision construite,
   `github.com/markh794/mhvtl`). Les paquets sont construits par `dpkg-buildpackage` sans modification du source.
2. **Textes de licence** : `/usr/share/doc/mhvtl/copyright`, `/usr/share/doc/kassette/copyright`.
3. **Source de kassette (AGPL-3.0, section 13)** : l'interface affiche, dans « À propos », le lien vers le dépôt de
   kassette ; toute version modifiée mise à disposition par le réseau doit offrir son propre source.
4. Mention dans l'interface (À propos) et dans le README des deux licences et de la séparation des programmes.

## Logos de la page Ports

Les schémas de la page Ports reprennent des logos de produits tiers (Veeam, Keycloak, GitHub) tirés de Simple Icons
(collection CC0-1.0). Les noms et logos cités sont des marques de leurs propriétaires respectifs, utilisés pour
désigner les produits ; la mention figure dans la page Ports et dans « À propos ».

## Conséquences pour les contributions

- Une modification de mhVTL (nouveau profil, correctif) se fait **dans mhVTL**, sous GPL-2.0, et se propose en amont ;
  elle n'est jamais copiée dans le code de kassette.
- Le code de kassette reste libre de toute portion de mhVTL : les formats de fichier sont produits par des
  générateurs écrits pour kassette (`kassette/mhvtl.py`) d'après la documentation (`device.conf(5)`,
  `fabrics.conf(5)`, `library_contents(5)`).
