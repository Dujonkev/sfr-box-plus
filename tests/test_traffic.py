"""Débit internet utilisé (compteurs UPnP)."""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.sfr_box_plus.const import DOMAIN
from custom_components.sfr_box_plus.traffic import delta, find_control

from .conftest import mock_box

LOCATION = "http://192.168.1.1:49152/gatedesc.xml"
CONTROL = "http://192.168.1.1:49152/ctl/common"
DESCRIPTION = """<?xml version="1.0"?>
<root xmlns="urn:schemas-upnp-org:device-1-0"><device>
<deviceType>urn:schemas-upnp-org:device:InternetGatewayDevice:2</deviceType>
<serviceList><service><serviceType>urn:schemas-upnp-org:service:Layer3Forwarding:1</serviceType>
<controlURL>/ctl/l3</controlURL></service></serviceList>
<deviceList><device><serviceList><service>
<serviceType>urn:schemas-upnp-org:service:WANCommonInterfaceConfig:1</serviceType>
<controlURL>/ctl/common</controlURL></service></serviceList></device></deviceList>
</device></root>"""


class Gateway:
    """Passerelle UPnP simulée."""

    def __init__(self) -> None:
        self.location = LOCATION
        self.received = 1000
        self.sent = 500
        self.broken = False

    async def discover(self, _hass: HomeAssistant, kind: str) -> list[SimpleNamespace]:
        return [SimpleNamespace(ssdp_location=self.location)] if kind.endswith(":2") else []

    async def answer(self, method, url, _data) -> AiohttpClientMockResponse:
        body = (
            f"<Envelope><NewTotalBytesReceived>{self.received}</NewTotalBytesReceived>"
            f"<NewTotalBytesSent>{self.sent}</NewTotalBytesSent></Envelope>"
        )
        return AiohttpClientMockResponse(method, url, status=500 if self.broken else 200, text=body)


@pytest.fixture
def gateway(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> Iterator[Gateway]:
    box = Gateway()
    mock_box(aioclient_mock)
    aioclient_mock.get(LOCATION, text=DESCRIPTION)
    aioclient_mock.post(CONTROL, side_effect=box.answer)
    module = "custom_components.sfr_box_plus.traffic"
    with patch(f"{module}.ssdp.async_get_discovery_info_by_st", box.discover):
        yield box


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _wait(hass: HomeAssistant, freezer: FrozenDateTimeFactory, s: int) -> None:
    freezer.tick(s)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _state(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> str | None:
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{entry.unique_id}_{key}")
    return hass.states.get(entity_id).state if entity_id else None


def test_delta() -> None:
    """Le compteur 32 bits repasse à zéro."""
    assert delta(1500, 1000) == 500
    assert delta(100, 2**32 - 50) == 150


def test_control_stays_on_the_box() -> None:
    """Une adresse de commande hors de la box est refusée."""
    assert find_control(DESCRIPTION, LOCATION)[0] == CONTROL
    elsewhere = DESCRIPTION.replace("/ctl/common", "http://203.0.113.9/ctl")
    assert find_control(elsewhere, LOCATION) is None


async def test_rates(
    hass: HomeAssistant,
    gateway: Gateway,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Débit, cumul, panne puis redémarrage de la box."""
    await _setup(hass, config_entry)
    assert _state(hass, config_entry, "download_rate") == STATE_UNKNOWN
    # 25 Mo et 2,5 Mo en 20 s : 10 et 1 Mbit/s.
    gateway.received += 25_000_000
    gateway.sent += 2_500_000
    await _wait(hass, freezer, 20)
    assert float(_state(hass, config_entry, "download_rate")) == pytest.approx(10)
    assert float(_state(hass, config_entry, "upload_rate")) == pytest.approx(1)
    assert float(_state(hass, config_entry, "data_received")) == pytest.approx(0.025)

    # Une lecture ratée ne se voit pas, et rien n'est perdu.
    gateway.broken = True
    await _wait(hass, freezer, 20)
    assert float(_state(hass, config_entry, "download_rate")) == pytest.approx(10)
    gateway.broken = False
    gateway.received += 10_000_000
    await _wait(hass, freezer, 20)
    assert float(_state(hass, config_entry, "download_rate")) == pytest.approx(2)
    assert float(_state(hass, config_entry, "data_received")) == pytest.approx(0.035)

    # Longue panne, et la box n'est plus annoncée en UPnP.
    gateway.broken = True
    gateway.location = "http://192.168.1.250:5000/desc.xml"
    for _ in range(4):
        await _wait(hass, freezer, 20)
    assert _state(hass, config_entry, "download_rate") == STATE_UNAVAILABLE
    # Compteurs repartis de zéro : aucun faux pic de 4 Go.
    gateway.broken = False
    gateway.received = gateway.sent = 10
    await _wait(hass, freezer, 20)
    assert _state(hass, config_entry, "download_rate") == STATE_UNKNOWN
    assert float(_state(hass, config_entry, "data_received")) == pytest.approx(0.035)

    # Le cumul survit au rechargement.
    gateway.location = LOCATION
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert float(_state(hass, config_entry, "data_received")) == pytest.approx(0.035)


async def test_box_seen_later(
    hass: HomeAssistant,
    gateway: Gateway,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Une autre passerelle est ignorée ; la box vue plus tard crée les capteurs."""
    gateway.location = "http://192.168.1.250:5000/desc.xml"
    await _setup(hass, config_entry)
    assert _state(hass, config_entry, "download_rate") is None
    assert _state(hass, config_entry, "connected_devices") == "3"
    gateway.location = LOCATION
    await _wait(hass, freezer, 20)
    assert _state(hass, config_entry, "download_rate") == STATE_UNKNOWN
