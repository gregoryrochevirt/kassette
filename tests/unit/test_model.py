import pytest
from pydantic import ValidationError

from kassette.model import Cartridge, Config, Initiator, Library, cartridge_range, json_schema


def lib(**kw):
    d = dict(id=10, name='lib1', generation='LTO9', drives=2, slots=24, map_slots=4, capacity_mb=1024, serial='KSABCD1')
    d.update(kw)
    return Library(**d)


def test_cartridge_range_lto9():
    assert cartridge_range('KAS', 0, 3, 'LTO9') == ['KAS000L9', 'KAS001L9', 'KAS002L9']
    assert cartridge_range('AB', 7, 1, 'LTO10') == ['AB0007LA']
    assert cartridge_range('KAS', 1, 1, 'LTO8', 'worm') == ['KAS001LY']
    assert cartridge_range('CLN', 1, 2, 'LTO9', 'clean') == ['CLN001CU', 'CLN002CU']


def test_cartridge_range_limits():
    with pytest.raises(ValueError):
        cartridge_range('KAS', 995, 10, 'LTO9')
    with pytest.raises(ValueError):
        cartridge_range('kas', 0, 1, 'LTO9')
    with pytest.raises(ValueError):
        cartridge_range('ABC', 0, 1, 'LTO9', 'clean')


def test_suffix_must_match_generation():
    with pytest.raises(ValidationError, match='suffix'):
        lib(cartridges=[Cartridge(barcode='KAS000L8', slot=1)])
    lib(cartridges=[Cartridge(barcode='KAS000L9', slot=1), Cartridge(barcode='KAS001LZ', slot=2, type='worm')])


def test_slot_conflicts():
    with pytest.raises(ValidationError, match='used twice'):
        lib(cartridges=[Cartridge(barcode='KAS000L9', slot=1), Cartridge(barcode='KAS001L9', slot=1)])
    with pytest.raises(ValidationError, match='beyond'):
        lib(cartridges=[Cartridge(barcode='KAS000L9', slot=25)])


def test_cleaning_prefix():
    with pytest.raises(ValidationError):
        lib(cartridges=[Cartridge(barcode='KAS000CU', slot=1, type='clean')])


def test_capacity_bounded_by_generation():
    with pytest.raises(ValidationError, match='capacity'):
        lib(generation='LTO5', capacity_mb=2_000_000)


def test_duplicate_barcode_across_libraries():
    a = lib(cartridges=[Cartridge(barcode='KAS000L9', slot=1)])
    b = lib(id=20, name='lib2', cartridges=[Cartridge(barcode='KAS000L9', slot=1)])
    with pytest.raises(ValidationError, match='two libraries'):
        Config(libraries=[a, b])


def test_initiator_names():
    Initiator(iqn='iqn.1991-05.com.microsoft:veeam01')
    with pytest.raises(ValidationError):
        Initiator(iqn='IQN.1991-05.com.microsoft:VEEAM')


def test_network_static_requires_gateway_in_network():
    with pytest.raises(ValidationError):
        Config.model_validate({'network': {'mode': 'static', 'address': '192.0.2.10/24', 'gateway': '198.51.100.1'}})
    Config.model_validate({'network': {'mode': 'static', 'address': '192.0.2.10/24', 'gateway': '192.0.2.254'}})


def test_schema_has_format():
    s = json_schema()
    assert s['title'] == 'kassette-config'
    assert 'libraries' in s['properties']
