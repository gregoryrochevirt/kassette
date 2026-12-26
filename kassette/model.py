"""Modèle de configuration de kassette : un document unique (format « kassette-config », version 1).

Le même modèle sert à l'état désiré enregistré sur l'appliance (/var/lib/kassette/config.json), au fichier de
configuration exporté / importé et lu au premier démarrage, et au schéma JSON publié (docs/kassette-config.schema.json).
Les secrets (TOTP du compte admin, secrets CHAP) ne sont jamais dans ce document en clair : ils vivent dans la
section « secrets » (chiffrée par phrase de passe dans un fichier, en clair seulement dans le magasin root de
l'appliance, /var/lib/kassette/secrets.json, mode 0600).
"""
from __future__ import annotations

import ipaddress
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FORMAT = 'kassette-config'
VERSION = 1

GENERATIONS = ('LTO5', 'LTO6', 'LTO7', 'LTO8', 'LTO9', 'LTO10')
# Suffixe de code-barres par génération (données, WORM) — convention LTO reprise de mhVTL (make_vtl_media)
SUFFIX = {'LTO5': ('L5', 'LV'), 'LTO6': ('L6', 'LW'), 'LTO7': ('L7', 'LX'), 'LTO8': ('L8', 'LY'),
          'LTO9': ('L9', 'LZ'), 'LTO10': ('LA', 'LH')}
# Capacité native en Mo (programme LTO) ; une cartouche peut être « réduite » pour les essais de fin de bande
NATIVE_MB = {'LTO5': 1_500_000, 'LTO6': 2_500_000, 'LTO7': 6_000_000, 'LTO8': 12_000_000, 'LTO9': 18_000_000,
             'LTO10': 30_000_000}
# Lecteur IBM émulé par génération (table tape_drives de mhVTL, usr/cmd/vtltape.c)
IBM_DRIVE = {'LTO5': 'ULT3580-TD5', 'LTO6': 'ULT3580-TD6', 'LTO7': 'ULT3580-TD7', 'LTO8': 'ULT3580-TD8',
             'LTO9': 'ULT3580-TD9', 'LTO10': 'ULT3580-TDA'}
PROFILES = {
    # changeur IBM TS3500 (3584) : personnalité IBM de mhVTL (customise_ibm_lu)
    'ibm': {'vendor': 'IBM', 'product': '03584L32', 'revision': '0100'},
    # changeur SMC générique : personnalité par défaut de mhVTL (default_smc_pm)
    'generic': {'vendor': 'KASSETTE', 'product': 'VTL', 'revision': '0100'},
}

NAME_RE = r'^[a-z][a-z0-9-]{0,30}$'
HOST_RE = r'^[a-z][a-z0-9-]{0,62}$'
BARCODE_RE = r'^[A-Z0-9]{1,12}$'
IQN_RE = r'^(iqn\.\d{4}-\d{2}\.[a-z0-9][a-z0-9.-]*(:[a-z0-9.:_-]+)?|eui\.[0-9a-f]{16}|naa\.([0-9a-f]{16}|[0-9a-f]{32}))$'
CHAP_USER_RE = r'^[!-~]{1,255}$'
# identifiant du compte admin : règle commune des appliances (3 à 32 caractères, minuscule en tête, sans point)
USER_RE = r'^[a-z][a-z0-9_-]{2,31}$'
SCRYPT_HASH = r'^scrypt\$15\$8\$1\$[A-Za-z0-9+/]{22}==\$[A-Za-z0-9+/]{43}=$'


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Meta(Strict):
    comment: str = Field('', max_length=500)
    exported_at: str | None = None
    exported_from: str | None = None
    kassette_version: str | None = None


class System(Strict):
    hostname: str = Field('kassette', pattern=HOST_RE)
    timezone: str = Field('Europe/Paris', pattern=r'^[A-Za-z_]+(/[A-Za-z0-9_+-]+){0,2}$')
    ntp: list[str] = Field(default_factory=lambda: ['0.debian.pool.ntp.org', '1.debian.pool.ntp.org'], max_length=8)

    @field_validator('ntp')
    @classmethod
    def _ntp(cls, v):
        for s in v:
            if not re.fullmatch(r'^[A-Za-z0-9.:-]{1,253}$', s):
                raise ValueError(f'invalid NTP server: {s}')
        return v


class Network(Strict):
    interface: str = Field('auto', pattern=r'^(auto|[a-z][a-z0-9]{1,14})$')
    mode: Literal['dhcp', 'static'] = 'dhcp'
    address: str | None = None        # 192.0.2.10/24
    gateway: str | None = None
    dns: list[str] = Field(default_factory=list, max_length=4)
    search: list[str] = Field(default_factory=list, max_length=6)    # domaines de recherche DNS (adresse fixe)

    @field_validator('search')
    @classmethod
    def _search(cls, v):
        for d in v:
            if not re.fullmatch(r'^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?'
                                r'(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$', d):
                raise ValueError(f'invalid search domain: {d}')
        return v

    @model_validator(mode='after')
    def _coherence(self):
        if self.mode == 'static':
            if not self.address:
                raise ValueError('address required in static mode')
            itf = ipaddress.ip_interface(self.address)
            if itf.version != 4 or itf.network.prefixlen in (0, 32):
                raise ValueError('IPv4 address with prefix expected (e.g. 192.0.2.10/24)')
            if self.gateway:
                gw = ipaddress.ip_address(self.gateway)
                if gw not in itf.network:
                    raise ValueError('the gateway must be in the network of the address')
        for d in self.dns:
            ipaddress.ip_address(d)
        return self


class Admin(Strict):
    username: str = Field('kassette-admin', pattern=USER_RE)
    password_hash: str | None = Field(None, pattern=SCRYPT_HASH)
    # double authentification (TOTP) exigée à la connexion ; False : mot de passe seul (choix à l'assistant, propriété
    # OVF kassette.admin_totp décochée, profil). Absent d'un fichier : True (comportement de la 0.1.0).
    totp: bool = True


ROLES = ('reader', 'operator', 'admin')       # Lecture, Opérateur, Administrateur : chaque niveau inclut le précédent
Role = Literal['reader', 'operator', 'admin']
_GROUP_RE = r'^[^\x00-\x1f]{1,256}$'


def _groups(v: list[str]) -> list[str]:
    for g in v:
        if not re.fullmatch(_GROUP_RE, g):
            raise ValueError(f'invalid group: {g}')
    return v


class Account(Strict):
    """Compte local supplémentaire (le compte principal est « admin »). TOTP : secret dans Secrets.accounts_totp."""
    username: str = Field(pattern=USER_RE)
    role: Role = 'reader'
    password_hash: str | None = Field(None, pattern=SCRYPT_HASH)
    totp: bool = False


class GroupRoles(Strict):
    admin: list[str] = Field(default_factory=list, max_length=32)
    operator: list[str] = Field(default_factory=list, max_length=32)
    reader: list[str] = Field(default_factory=list, max_length=32)

    _v = field_validator('admin', 'operator', 'reader')(classmethod(lambda cls, v: _groups(v)))


class Oidc(Strict):
    """Keycloak (OIDC) : flux « authorization code » + PKCE ; secret du client dans Secrets.oidc_secret."""
    enabled: bool = False
    issuer: str = Field('', max_length=500, pattern=r'^(https://\S+)?$')
    client_id: str = Field('kassette', pattern=r'^[A-Za-z0-9._:-]{1,200}$')
    scopes: str = Field('openid profile email', pattern=r'^[A-Za-z0-9._: -]{1,300}$')
    groups_claim: str = Field('groups', pattern=r'^[A-Za-z0-9._:-]{1,100}$')
    username_claim: str = Field('preferred_username', pattern=r'^[A-Za-z0-9._:-]{1,100}$')
    groups: GroupRoles = Field(default_factory=lambda: GroupRoles(admin=['dl-kassette-fc'], operator=['dl-kassette-rw'],
                                                                   reader=['dl-kassette-ro']))


class Ad(Strict):
    """Active Directory en LDAPS : compte de liaison (mot de passe dans Secrets.ad_password), groupes imbriqués."""
    enabled: bool = False
    servers: list[str] = Field(default_factory=list, max_length=8)
    base_dn: str = Field('', max_length=500)
    bind_dn: str = Field('', max_length=500)
    user_attribute: str = Field('sAMAccountName', pattern=r'^[A-Za-z][A-Za-z0-9-]{0,63}$')
    ca_pem: str = Field('', max_length=20000)
    groups: GroupRoles = Field(default_factory=GroupRoles)

    @field_validator('servers')
    @classmethod
    def _servers(cls, v):
        for u in v:
            if not re.fullmatch(r'^ldaps://[A-Za-z0-9.-]{1,253}(:\d{1,5})?$', u):
                raise ValueError(f'invalid LDAPS server: {u}')
        return v


class Access(Strict):
    oidc: Oidc = Field(default_factory=Oidc)
    ad: Ad = Field(default_factory=Ad)
    accounts: list[Account] = Field(default_factory=list, max_length=32)
    ssh_keys: list[str] = Field(default_factory=list, max_length=32)     # clés autorisées du compte kassette-ops

    @field_validator('ssh_keys')
    @classmethod
    def _keys(cls, v):
        for k in v:
            if not re.fullmatch(r'^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com) '
                                r'[A-Za-z0-9+/=]{40,1000}( [!-~][ -~]{0,200})?$', k):
                raise ValueError('invalid SSH public key')
        return v


class Smtp(Strict):
    provider: Literal['relay', 'gmail', 'm365', 'outlook'] = 'relay'
    host: str = Field('', pattern=r'^[A-Za-z0-9.-]{0,253}$')
    port: int = Field(587, ge=1, le=65535)
    security: Literal['none', 'starttls', 'tls'] = 'starttls'
    auth: Literal['none', 'password', 'xoauth2'] = 'none'
    username: str = Field('', max_length=320)
    sender: str = Field('', max_length=320)
    oauth_tenant: str = Field('common', pattern=r'^[A-Za-z0-9.-]{1,100}$')
    oauth_client_id: str = Field('', pattern=r'^[A-Za-z0-9-]{0,64}$')


class Alerts(Strict):
    enabled: bool = False
    smtp: Smtp = Field(default_factory=Smtp)
    recipients: list[str] = Field(default_factory=list, max_length=16)
    report: Literal['off', 'daily', 'weekly'] = 'off'
    report_hour: int = Field(7, ge=0, le=23)

    @field_validator('recipients')
    @classmethod
    def _rcpt(cls, v):
        for a in v:
            if not re.fullmatch(r'^[^@\s]{1,64}@[A-Za-z0-9.-]{1,253}$', a):
                raise ValueError(f'invalid e-mail address: {a}')
        return v


class Syslog(Strict):
    """Envoi des journaux à un serveur syslog distant (rsyslog, RFC 5424)."""
    enabled: bool = False
    host: str = Field('', pattern=r'^[A-Za-z0-9.:-]{0,253}$')
    port: int = Field(514, ge=1, le=65535)
    protocol: Literal['udp', 'tcp', 'tls'] = 'udp'
    severity: Literal['emerg', 'alert', 'crit', 'err', 'warning', 'notice', 'info', 'debug'] = 'info'
    ca_pem: str = Field('', max_length=20000)


class Updates(Strict):
    source: Literal['github', 'gitlab', 'http', 'file'] = 'github'
    url: str = Field('', max_length=500, pattern=r'^(https?://\S+)?$')    # GitLab : URL du projet ; HTTP : URL de latest.json


class Iscsi(Strict):
    base_name: str | None = Field(None, pattern=r'^iqn\.\d{4}-\d{2}\.[a-z0-9][a-z0-9.-]*(:[a-z0-9.:_-]+)?$')
    portals: list[str] = Field(default_factory=list, max_length=8)        # 192.0.2.10:3260 ; vide : 0.0.0.0:3260
    allowed_networks: list[str] = Field(default_factory=list, max_length=16)

    @field_validator('portals')
    @classmethod
    def _portals(cls, v):
        for p in v:
            host, _, port = p.rpartition(':') if p.count(':') == 1 else (p, '', '')
            ipaddress.ip_address(host or p)
            if port and not (port.isdigit() and 1 <= int(port) <= 65535):
                raise ValueError(f'invalid port: {p}')
        return v

    @field_validator('allowed_networks')
    @classmethod
    def _nets(cls, v):
        for n in v:
            ipaddress.ip_network(n, strict=True)
        return v


class Initiator(Strict):
    iqn: str = Field(pattern=IQN_RE, max_length=223)
    chap_user: str | None = Field(None, pattern=CHAP_USER_RE)
    comment: str = Field('', max_length=200)


class Cartridge(Strict):
    barcode: str = Field(pattern=BARCODE_RE)
    slot: int | None = Field(None, ge=1)          # None : hors bibliothèque (au coffre / créée sans emplacement)
    type: Literal['data', 'worm', 'clean'] = 'data'


class Library(Strict):
    id: int = Field(ge=10, le=90, multiple_of=10)    # identifiant mhVTL ; lecteurs id+1 … id+8
    name: str = Field(pattern=NAME_RE)
    profile: Literal['ibm', 'generic'] = 'ibm'
    generation: Literal['LTO5', 'LTO6', 'LTO7', 'LTO8', 'LTO9', 'LTO10'] = 'LTO9'
    drives: int = Field(2, ge=1, le=8)
    slots: int = Field(24, ge=4, le=500)
    map_slots: int = Field(4, ge=1, le=16)
    capacity_mb: int = Field(51_200, ge=100, le=40_000_000)    # capacité de chaque cartouche (Mo)
    compression: Literal['zstd', 'lz4', 'lzo', 'zlib', 'off'] = 'zstd'
    serial: str | None = Field(None, pattern=r'^[A-Z0-9]{4,10}$')   # préfixe des numéros de série (attribué)
    cartridges: list[Cartridge] = Field(default_factory=list, max_length=600)
    initiators: list[Initiator] = Field(default_factory=list, max_length=32)
    demo_mode: bool = False

    @model_validator(mode='after')
    def _coherence(self):
        seen, slots = set(), set()
        data_sfx, worm_sfx = SUFFIX[self.generation]
        for c in self.cartridges:
            if c.barcode in seen:
                raise ValueError(f'duplicate barcode: {c.barcode}')
            seen.add(c.barcode)
            if c.slot is not None:
                if c.slot > self.slots:
                    raise ValueError(f'{c.barcode}: slot {c.slot} beyond {self.slots}')
                if c.slot in slots:
                    raise ValueError(f'slot {c.slot} used twice')
                slots.add(c.slot)
            if c.type == 'clean':
                if not c.barcode.startswith('CLN'):
                    raise ValueError(f'{c.barcode}: a cleaning cartridge starts with CLN')
            elif len(c.barcode) == 8:
                sfx = c.barcode[6:]
                attendu = worm_sfx if c.type == 'worm' else data_sfx
                if sfx != attendu:
                    raise ValueError(f'{c.barcode}: suffix {sfx} does not match {self.generation} '
                                     f'({c.type}, expected {attendu})')
        names = set()
        for i in self.initiators:
            if i.iqn in names:
                raise ValueError(f'duplicate initiator: {i.iqn}')
            names.add(i.iqn)
        if self.capacity_mb > NATIVE_MB[self.generation]:
            raise ValueError(f'capacity beyond the native capacity of {self.generation} '
                             f'({NATIVE_MB[self.generation]} MB)')
        return self


class EncryptedSecrets(Strict):
    kdf: Literal['scrypt-n15-r8-p1'] = 'scrypt-n15-r8-p1'
    salt: str
    nonce: str
    ct: str


class Secrets(Strict):
    """Secrets en clair (jamais écrits ainsi dans un fichier exporté)."""
    admin_totp: str | None = Field(None, pattern=r'^[A-Z2-7]{16,64}$')
    accounts_totp: dict[str, str] = Field(default_factory=dict)        # comptes locaux supplémentaires
    oidc_secret: str | None = Field(None, max_length=500)
    ad_password: str | None = Field(None, max_length=500)
    smtp_password: str | None = Field(None, max_length=500)
    smtp_oauth_refresh: str | None = Field(None, max_length=8000)
    # clé « <id bibliothèque>/<iqn> » → secret CHAP (12 à 255 octets imprimables, sans blanc)
    chap: dict[str, str] = Field(default_factory=dict)

    @field_validator('chap')
    @classmethod
    def _chap(cls, v):
        for k, s in v.items():
            if not re.fullmatch(r'^[1-9]0/\S+$', k):
                raise ValueError(f'invalid CHAP key: {k}')
            if not re.fullmatch(r'^[!-~]{12,255}$', s):
                raise ValueError('CHAP secret: 12 to 255 printable characters without spaces')
        return v


class Config(Strict):
    format: Literal['kassette-config'] = FORMAT
    version: Literal[1] = VERSION
    meta: Meta = Field(default_factory=Meta)
    system: System = Field(default_factory=System)
    network: Network = Field(default_factory=Network)
    admin: Admin = Field(default_factory=Admin)
    iscsi: Iscsi = Field(default_factory=Iscsi)
    access: Access = Field(default_factory=Access)
    alerts: Alerts = Field(default_factory=Alerts)
    syslog: Syslog = Field(default_factory=Syslog)
    updates: Updates = Field(default_factory=Updates)
    libraries: list[Library] = Field(default_factory=list, max_length=9)
    # dans un fichier : secrets chiffrés (encrypted) ou absents ; « plain » n'est accepté qu'à l'import local
    secrets: EncryptedSecrets | None = None

    @model_validator(mode='after')
    def _coherence(self):
        ids, names, bcs = set(), set(), {}
        for lib in self.libraries:
            if lib.id in ids:
                raise ValueError(f'duplicate library identifier: {lib.id}')
            if lib.name in names:
                raise ValueError(f'duplicate library name: {lib.name}')
            ids.add(lib.id)
            names.add(lib.name)
            for c in lib.cartridges:
                if c.barcode in bcs:
                    raise ValueError(f'barcode {c.barcode} in two libraries ({bcs[c.barcode]}, {lib.name})')
                bcs[c.barcode] = lib.name
        return self

    def library(self, ident: int | str) -> Library | None:
        for lib in self.libraries:
            if lib.id == ident or lib.name == ident:
                return lib
        return None


def cartridge_range(prefix: str, start: int, count: int, generation: str, kind: str = 'data') -> list[str]:
    """Codes-barres LTO : préfixe (lettres/chiffres) + numéro sur 6 - len(préfixe) chiffres + suffixe de génération."""
    if not re.fullmatch(r'^[A-Z]{1,5}$', prefix):
        raise ValueError('prefix: 1 to 5 capital letters')
    width = 6 - len(prefix)
    if count < 1 or start < 0 or start + count - 1 >= 10 ** width:
        raise ValueError(f'range out of bounds ({10 ** width} numbers at most with this prefix)')
    sfx = 'CU' if kind == 'clean' else SUFFIX[generation][1 if kind == 'worm' else 0]
    if kind == 'clean':
        if prefix != 'CLN':
            raise ValueError('a cleaning cartridge has the CLN prefix')
    return [f'{prefix}{n:0{width}d}{sfx}' for n in range(start, start + count)]


def json_schema() -> dict:
    s = Config.model_json_schema()
    s['$schema'] = 'https://json-schema.org/draft/2020-12/schema'
    s['$id'] = 'https://github.com/gregoryrochevirt/kassette/docs/kassette-config.schema.json'
    s['title'] = 'kassette-config'
    return s
