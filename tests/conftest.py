"""Fixtures SFR Box Plus : réponses XML au format de la Box 8 (anonymisées)."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from homeassistant.core import HomeAssistant

from custom_components.sfr_box_plus.const import CONF_TOKEN, DOMAIN

HOST = "192.168.1.1"
URL = f"http://{HOST}/api/1.0/"
BOX_MAC = "6c:38:a1:00:00:01"
TOKEN = "0123456789abcdef0123456789abcdef"

XML = '<?xml version="1.0" ?>\n<rsp stat="ok" version="1.0">\n{}\n</rsp>'

SYSTEM = XML.format(
    f'<system product_id="BOX8F-UBE-r0" serial_number="SN0000000000" mac_addr="{BOX_MAC.upper()}" '
    'net_mode="router" net_infra="ftth" uptime="3446687" current_datetime="202611302218" '
    'version_mainfirmware="BOX8-MAIN-R4.0.50" '
    'refclient="" idur="XXXX" alimvoltage="3303" temperature="35000" />'
)
WAN = XML.format(
    '<wan status="up" uptime="3446523" ip_addr="203.0.113.7" infra="ftth" mode="ftth/routed" '
    'infra6="Only" status6="up" uptime6="3446523" ipv6_addr="2001:db8:1:1b00::/56" />'
)
FTTH = XML.format('<ftth status="up" wanfibre="in" />')
DSL = XML.format(
    '<dsl status="up" linemode="VDSL2" uptime="12345" rate_down="42000" rate_up="8500" '
    'noise_down="6.4" noise_up="7.1" attenuation_down="14.2" attenuation_up="9.5" />'
)
HOSTS = XML.format(
    '<host type="pc" name="Telephone-Salon" ip="192.168.1.5" mac="AA:BB:CC:00:00:01" iface="wlan1" probe="51" alive="51" status="online" />\n'
    '<host type="pc" name="Camera" ip="192.168.1.149" mac="AA:BB:CC:00:00:02" iface="wlan0" probe="51" alive="51" status="online" />\n'
    '<host type="pc" name="" ip="192.168.1.30" mac="AA:BB:CC:00:00:03" iface="lan1" probe="51" alive="51" status="online" />\n'
    '<host type="pc" name="Tablette" ip="192.168.1.71" mac="AA:BB:CC:00:00:04" iface="wlan1" probe="51" alive="51" status="offline" />'
)
VOIP = XML.format('<voip status="up" infra="adsl" hook_status="onhook" callhistory_active="on" />')
VOIP_FTTH = XML.format(
    '<voip status="up" infra="ftth" hook_status="onhook" callhistory_active="on" />'
)
AUTH_NEEDED = '<?xml version="1.0" ?>\n<rsp stat="fail" version="1.0">\n<err code="115" msg="Authentication needed" />\n</rsp>'
METHOD_NOT_FOUND = '<?xml version="1.0" ?>\n<rsp stat="fail" version="1.0">\n<err code="112" msg="Method not found" />\n</rsp>'
BUTTON_NOT_PUSHED = '<?xml version="1.0" ?>\n<rsp stat="fail" version="1.0">\n<err code="203" msg="Push button not pushed" />\n</rsp>'
GET_TOKEN = XML.format(f'<auth token="{TOKEN}" method="button" />')
CHECK_TOKEN_OK = XML.format(f'<auth token="{TOKEN}" />')
OK = XML.format("")
WLAN = XML.format(
    '<wlan active="on" channel="6" mode="11ax"><wl0 ssid="SFR_ABCD" enc="WPA2-PSK" /></wlan>'
)


def mock_box(
    aioclient_mock: AiohttpClientMocker,
    *,
    token_valid: bool = True,
    hosts: str = HOSTS,
    wan: str | None = None,
    system: str | None = None,
    ftth: str | None = None,
    dsl: str | None = None,
    voip: str | None = None,
    wlan: str | None = None,
) -> None:
    """Simule la box : routes selon le paramètre ``method``."""

    async def _route(method, url, data):
        from pytest_homeassistant_custom_component.test_util.aiohttp import (
            AiohttpClientMockResponse,
        )

        api_method = url.query.get("method")
        voip_body = voip if voip is not None else VOIP
        body = {
            "system.getInfo": system or SYSTEM,
            "wan.getInfo": wan or WAN,
            "ftth.getInfo": ftth if ftth is not None else FTTH,
            "dsl.getInfo": dsl if dsl is not None else METHOD_NOT_FOUND,
            "lan.getHostsList": hosts,
            "auth.getToken": GET_TOKEN,
            "auth.checkToken": CHECK_TOKEN_OK,
            "voip.getInfo": voip_body if token_valid and url.query.get("token") else AUTH_NEEDED,
            "system.reboot": OK if token_valid and url.query.get("token") else AUTH_NEEDED,
            "wlan.getInfo": wlan if wlan is not None else WLAN,
            "wlan.enable": OK if token_valid and url.query.get("token") else AUTH_NEEDED,
            "wlan.disable": OK if token_valid and url.query.get("token") else AUTH_NEEDED,
        }.get(api_method, AUTH_NEEDED)
        return AiohttpClientMockResponse(method, url, text=body)

    aioclient_mock.get(URL, side_effect=_route)
    aioclient_mock.post(URL, side_effect=_route)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Active les intégrations personnalisées."""


@pytest.fixture(autouse=True)
def no_ssdp(hass: HomeAssistant) -> Iterator[None]:
    """Pas de vraie recherche UPnP sur le réseau pendant les tests."""
    hass.config.components.add("ssdp")
    with patch(
        "custom_components.sfr_box_plus.traffic.ssdp.async_get_discovery_info_by_st",
        AsyncMock(return_value=[]),
    ):
        yield


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """Entrée appairée."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="SFR Box (BOX8F-UBE-r0)",
        unique_id=BOX_MAC,
        data={"host": HOST, CONF_TOKEN: TOKEN},
    )
