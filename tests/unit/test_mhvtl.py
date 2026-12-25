from kassette import mhvtl
from kassette.model import Cartridge, Config, Initiator, Library


def cfg():
    lib = Library(id=10, name='lib1', generation='LTO9', drives=2, slots=6, map_slots=2, capacity_mb=1024,
                  serial='KSABCD1', compression='zstd',
                  cartridges=[Cartridge(barcode='KAS000L9', slot=1), Cartridge(barcode='CLN001CU', slot=6, type='clean')],
                  initiators=[Initiator(iqn='iqn.1993-08.org.debian:01:abc', chap_user='bareos')])
    c = Config(libraries=[lib])
    c.system.hostname = 'kassette-test'
    return c


def test_device_conf_library_and_drives():
    t = mhvtl.device_conf(cfg(), '/srv/c')
    assert 'Library: 10 CHANNEL: 00 TARGET: 00 LUN: 00' in t
    assert ' Product identification: 03584L32' in t
    assert 'Drive: 11 CHANNEL: 00 TARGET: 01 LUN: 00' in t
    assert ' Library ID: 10 Slot: 02' in t
    assert ' Product identification: ULT3580-TD9' in t
    assert ' Unit serial number: KSABCD1D2' in t
    assert ' Home directory: /srv/c/10' in t
    assert ' Compression type: zstd' in t


def test_generic_profile():
    c = cfg()
    c.libraries[0].profile = 'generic'
    assert ' Vendor identification: KASSETTE' in mhvtl.device_conf(c)


def test_library_contents_roundtrip():
    lib = cfg().libraries[0]
    t = mhvtl.library_contents(lib)
    assert 'Drive 2:' in t and 'MAP 2:' in t and 'Slot 6: CLN001CU' in t and 'Slot 2:\n' in t
    p = mhvtl.parse_library_contents(t)
    assert p['slots'] == {1: 'KAS000L9', 6: 'CLN001CU'}


def test_fabrics_conf_chap():
    c = cfg()
    t = mhvtl.fabrics_conf(c, {'10/iqn.1993-08.org.debian:01:abc': 'AAAAAAAAAAAAAAAA'})
    assert 'iSCSI target: 10' in t
    assert ' Target name: iqn.2003-01.org.linux-iscsi.kassette-test:kassette.lib1' in t
    assert '  Initiator CHAP name: bareos' in t
    assert '  Initiator CHAP secret: AAAAAAAAAAAAAAAA' in t


def test_fabrics_conf_missing_secret():
    import pytest
    with pytest.raises(ValueError):
        mhvtl.fabrics_conf(cfg(), {})


def test_library_without_initiator_not_exported():
    c = cfg()
    c.libraries[0].initiators = []
    assert 'iSCSI target' not in mhvtl.fabrics_conf(c, {})


def test_mktape_args():
    lib = cfg().libraries[0]
    a = mhvtl.mktape_args(lib, 'KAS000L9', 'worm', '/etc/mhvtl', '/srv/c')
    assert a == ['mktape', '-l', '10', '-m', 'KAS000L9', '-s', '1024', '-t', 'WORM', '-d', 'LTO9', '-C', '/etc/mhvtl',
                 '-H', '/srv/c/10']


MTX = """  Storage Changer /dev/sg4:2 Drives, 28 Slots ( 4 Import/Export )
Data Transfer Element 0:Full (Storage Element 1 Loaded):VolumeTag = KAS000L9
Data Transfer Element 1:Empty
      Storage Element 1:Empty
      Storage Element 2:Full :VolumeTag=KAS001L9
      Storage Element 25 IMPORT/EXPORT:Full :VolumeTag=KAS050L9
      Storage Element 26 IMPORT/EXPORT:Empty
"""


def test_parse_mtx():
    r = mhvtl.parse_mtx_status(MTX)
    assert r['drives'][0] == {'index': 0, 'full': True, 'from_slot': 1, 'barcode': 'KAS000L9'}
    assert r['drives'][1]['full'] is False
    assert r['slots'][1] == {'element': 2, 'full': True, 'barcode': 'KAS001L9'}
    assert r['map'][0]['barcode'] == 'KAS050L9' and len(r['map']) == 2


def test_serial_prefix_stable():
    assert mhvtl.serial_prefix('ab12cd34ef', 10) == 'KSAB121'
    assert mhvtl.serial_prefix('ab12cd34ef', 20) == 'KSAB122'


def test_configured_units():
    from kassette import model
    from kassette.agent import ops
    cfg = model.Config.model_validate({'libraries': [
        {'id': 10, 'name': 'a', 'drives': 2, 'slots': 10, 'serial': 'KS00001'},
        {'id': 20, 'name': 'b', 'drives': 1, 'slots': 10, 'serial': 'KS00002'}]})
    units = ops.configured_units(mhvtl.device_conf(cfg, '/var/lib/kassette/cartridges'))
    assert units == ['vtllibrary@10.service', 'vtltape@11.service', 'vtltape@12.service',
                     'vtllibrary@20.service', 'vtltape@21.service']
