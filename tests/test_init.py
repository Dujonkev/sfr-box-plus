"""Tests de l'intégration chargée (capteurs, trackers, bouton, jeton expiré)."""

from __future__ import annotations

from datetime import timedelta
import pytest
from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_HOME, STATE_NOT_HOME, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.util import dt as dt_util

from custom_components.sfr_box_plus import async_remove_config_entry_device, async_remove_entry
from custom_components.sfr_box_plus.const import (
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_TRACKED,
    DOMAIN,
    SERVICE_FORGET_KNOWN_HOSTS,
    SERVICE_RESET_OUTAGES,
)
from custom_components.sfr_box_plus.device_tracker import TRACKER_HAS_DEVICE, SfrDeviceTracker
from custom_components.sfr_box_plus.diagnostics import async_get_config_entry_diagnostics

from .conftest import DSL, METHOD_NOT_FOUND, SYSTEM, URL, VOIP_FTTH, mock_box


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _assert_no_empty_device(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Chaque appareil de l'intégration porte au moins une entité."""
    ent_reg = er.async_get(hass)
    for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id):
        assert er.async_entries_for_device(ent_reg, device.id), device.name


def _entity(hass: HomeAssistant, domain: str, key: str, entry: MockConfigEntry) -> str:
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(domain, DOMAIN, f"{entry.unique_id}_{key}")
    assert entity_id, key
    return entity_id


async def test_entities(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Capteurs, capteurs binaires et trackers créés avec les bonnes valeurs."""
    mock_box(aioclient_mock)
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, options={"tracked_devices": ["aa:bb:cc:00:00:01"]}
    )
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED

    def state(domain: str, key: str) -> str:
        return hass.states.get(_entity(hass, domain, key, config_entry)).state

    assert state("sensor", "connected_devices") == "3"
    assert state("sensor", "wifi_5_devices") == "1"
    assert state("sensor", "wifi_2_4_devices") == "1"
    assert state("sensor", "ethernet_devices") == "1"
    assert state("sensor", "wan_ip") == "203.0.113.7"
    assert state("sensor", "temperature") == "35.0"
    assert state("sensor", "net_infra") == "ftth"
    assert state("sensor", "firmware_version") == "BOX8-MAIN-R4.0.50"
    assert float(state("sensor", "ongoing_outage_duration")) == 0
    assert state("binary_sensor", "internet") == "on"
    assert state("binary_sensor", "fiber") == "on"
    assert state("binary_sensor", "paired") == "on"
    assert state("button", "reboot") != STATE_UNAVAILABLE

    boot = dt_util.parse_datetime(state("sensor", "last_boot"))
    assert abs((dt_util.utcnow() - boot).total_seconds() - 3446687) < 120

    registry = er.async_get(hass)
    phone = registry.async_get_entity_id("device_tracker", DOMAIN, "aa:bb:cc:00:00:01")
    tablet = registry.async_get_entity_id("device_tracker", DOMAIN, "aa:bb:cc:00:00:04")
    assert hass.states.get(phone).state == STATE_HOME
    assert hass.states.get(phone).attributes["connection"] == "wifi_5"
    # Appareil non coché : pas de traceur ni d'appareil.
    assert tablet is None
    _assert_no_empty_device(hass, config_entry)

    # Coché dans les options : son traceur apparaît et suit l'état vu par la box.
    hass.config_entries.async_update_entry(
        config_entry, options={"tracked_devices": ["aa:bb:cc:00:00:04"]}
    )
    await hass.async_block_till_done()
    tablet = registry.async_get_entity_id("device_tracker", DOMAIN, "aa:bb:cc:00:00:04")
    assert hass.states.get(tablet).state == STATE_NOT_HOME

    # Décochés : traceurs et appareils retirés, seule la box reste.
    hass.config_entries.async_update_entry(config_entry, options={"tracked_devices": []})
    await hass.async_block_till_done()
    assert registry.async_get_entity_id("device_tracker", DOMAIN, "aa:bb:cc:00:00:04") is None
    assert registry.async_get_entity_id("device_tracker", DOMAIN, "aa:bb:cc:00:00:01") is None
    _assert_no_empty_device(hass, config_entry)


async def test_reboot(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Le bouton envoie system.reboot en POST avec le jeton."""
    mock_box(aioclient_mock)
    await _setup(hass, config_entry)
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": _entity(hass, "button", "reboot", config_entry)},
        blocking=True,
    )
    method, url, _, _ = aioclient_mock.mock_calls[-1]
    assert method == "POST"
    assert url.query["method"] == "system.reboot"


async def test_token_lost(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Jeton expiré : capteurs toujours là, réappairage proposé sans issue dupliquée."""
    mock_box(aioclient_mock, token_valid=False)
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED
    assert config_entry.data[CONF_TOKEN] is None
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"pairing_lost_{config_entry.entry_id}")
    assert issue is None
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert any(f["context"]["source"] == "reauth" for f in flows)
    assert hass.states.get(_entity(hass, "sensor", "connected_devices", config_entry)).state == "3"
    # L'interrupteur Wi-Fi reste enregistré (indisponible tant que non appairé).
    assert hass.states.get(_entity(hass, "switch", "wifi", config_entry)).state == STATE_UNAVAILABLE


async def test_unpaired_button(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Sans appairage, le bouton de redémarrage est indisponible."""
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="6c:38:a1:00:00:01", data={"host": "192.168.1.1", CONF_TOKEN: None}
    )
    mock_box(aioclient_mock)
    await _setup(hass, entry)
    assert hass.states.get(_entity(hass, "button", "reboot", entry)).state == STATE_UNAVAILABLE
    assert hass.states.get(_entity(hass, "binary_sensor", "paired", entry)).state == "off"


async def test_box_unreachable(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Box injoignable au démarrage : nouvel essai plus tard."""
    aioclient_mock.get(URL, exc=TimeoutError())
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_new_device_tracked(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Un appareil qui apparaît plus tard reçoit son tracker."""
    from .conftest import HOSTS

    mock_box(aioclient_mock)
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(config_entry, options={"track_new_devices": True})
    await _setup(hass, config_entry)
    aioclient_mock.clear_requests()
    mock_box(
        aioclient_mock,
        hosts=HOSTS.replace(
            "</rsp>",
            '<host type="pc" name="Nouveau" ip="192.168.1.80" mac="AA:BB:CC:00:00:09" iface="lan2" status="online" />\n</rsp>',
        ),
    )
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done(wait_background_tasks=True)
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("device_tracker", DOMAIN, "aa:bb:cc:00:00:09")


async def test_diagnostics(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Les diagnostics masquent jeton, MAC, IP, SSID, tracked_devices et numéro de série."""
    mock_box(aioclient_mock)
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, options={CONF_TRACKED: ["aa:bb:cc:00:00:01"]}
    )
    await _setup(hass, config_entry)
    diag = await async_get_config_entry_diagnostics(hass, config_entry)
    text = str(diag)
    for secret in (
        "0123456789abcdef",
        "SN0000000000",
        "203.0.113.7",
        "6C:38:A1",
        "aa:bb:cc",
        "SFR_ABCD",
    ):
        assert secret not in text
    assert diag["hosts"]["online"] == 3
    assert diag["wlan"]["active"] == "on"
    assert "total" in diag["outages"]


async def test_token_lost_does_not_reload(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Effacer un jeton expiré ne recharge pas l'intégration (seules les options le font)."""
    mock_box(aioclient_mock)
    await _setup(hass, config_entry)
    with patch.object(hass.config_entries, "async_reload") as reload:
        hass.config_entries.async_update_entry(
            config_entry, data={**config_entry.data, CONF_TOKEN: None}
        )
        await hass.async_block_till_done()
        reload.assert_not_called()
        hass.config_entries.async_update_entry(config_entry, options={"track_new_devices": True})
        await hass.async_block_till_done()
        reload.assert_called_once()


async def test_new_device_event(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Un appareil jamais vu déclenche l'événement ; les appareils déjà là non."""
    from homeassistant.core import Event

    from custom_components.sfr_box_plus.const import EVENT_NEW_DEVICE

    from .conftest import HOSTS

    events: list[Event] = []
    hass.bus.async_listen(EVENT_NEW_DEVICE, events.append)
    mock_box(aioclient_mock)
    await _setup(hass, config_entry)
    assert events == []
    event_entity = _entity(hass, "event", "new_device", config_entry)
    assert hass.states.get(event_entity).state == "unknown"

    aioclient_mock.clear_requests()
    mock_box(
        aioclient_mock,
        hosts=HOSTS.replace(
            "</rsp>",
            '<host type="pc" name="Inconnu" ip="192.168.1.99" mac="AA:BB:CC:00:00:99" iface="wlan1" status="online" />\n</rsp>',
        ),
    )
    for _ in range(2):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
        await hass.async_block_till_done(wait_background_tasks=True)
    assert len(events) == 1
    assert events[0].data["mac"] == "aa:bb:cc:00:00:99"
    assert events[0].data["connection"] == "wifi_5"
    state = hass.states.get(event_entity)
    assert state.attributes["event_type"] == "new_device"
    assert state.attributes["name"] == "Inconnu"


async def test_wifi_switch(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """L'interrupteur Wi-Fi suit la box et envoie wlan.disable / wlan.enable."""
    mock_box(aioclient_mock)
    await _setup(hass, config_entry)
    wifi = _entity(hass, "switch", "wifi", config_entry)
    state = hass.states.get(wifi)
    assert state.state == "on"
    assert state.attributes["ssid"] == "SFR_ABCD"
    assert state.attributes["friendly_name"].endswith("Wi-Fi")
    await hass.services.async_call("switch", "turn_off", {"entity_id": wifi}, blocking=True)
    posts = [c for c in aioclient_mock.mock_calls if c[0] == "POST"]
    assert posts[-1][1].query["method"] == "wlan.disable"
    assert posts[-1][1].query["token"]


async def test_outage_history(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry, freezer
) -> None:
    """Une coupure du lien WAN est comptée, datée et mesurée."""
    from .conftest import WAN

    mock_box(aioclient_mock)
    await _setup(hass, config_entry)
    today = _entity(hass, "sensor", "outages_today", config_entry)
    assert hass.states.get(today).state == "0"

    coordinator = config_entry.runtime_data
    aioclient_mock.clear_requests()
    mock_box(aioclient_mock, wan=WAN.replace('status="up"', 'status="down"', 1))
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(today).state == "1"
    assert hass.states.get(_entity(hass, "sensor", "last_outage", config_entry)).state not in (
        "unknown",
        "unavailable",
    )

    freezer.tick(timedelta(minutes=4))
    aioclient_mock.clear_requests()
    mock_box(aioclient_mock)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    duration = hass.states.get(_entity(hass, "sensor", "last_outage_duration", config_entry))
    assert float(duration.state) == pytest.approx(4, abs=0.2)
    assert hass.states.get(_entity(hass, "sensor", "outages_total", config_entry)).state == "1"
    last_outage = hass.states.get(_entity(hass, "sensor", "last_outage", config_entry))
    assert "ongoing_since" in last_outage.attributes
    assert "en_cours_depuis" not in last_outage.attributes


async def test_no_phantom_new_device_on_failed_poll_and_multi_host(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Un poll en échec ne réémet pas new_device ; 2 nouveaux appareils sont tous émis."""
    from .conftest import HOSTS

    mock_box(aioclient_mock)
    await _setup(hass, config_entry)
    event_entity = _entity(hass, "event", "new_device", config_entry)

    seen_macs: list[str] = []

    def _on_state(event) -> None:
        new_state = event.data.get("new_state")
        if new_state and new_state.attributes.get("mac"):
            seen_macs.append(new_state.attributes["mac"])

    hass.bus.async_listen("state_changed", _on_state)

    aioclient_mock.clear_requests()
    mock_box(
        aioclient_mock,
        hosts=HOSTS.replace(
            "</rsp>",
            '<host type="pc" name="DevA" ip="192.168.1.91" mac="AA:BB:CC:00:00:91" iface="wlan1" status="online" />\n'
            '<host type="pc" name="DevB" ip="192.168.1.92" mac="AA:BB:CC:00:00:92" iface="lan1" status="online" />\n</rsp>',
        ),
    )
    coordinator = config_entry.runtime_data
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert sorted(seen_macs) == ["aa:bb:cc:00:00:91", "aa:bb:cc:00:00:92"]

    # Poll en échec : aucun événement fantôme réémis.
    seen_macs.clear()
    aioclient_mock.clear_requests()
    aioclient_mock.get(URL, exc=TimeoutError())
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert seen_macs == []
    assert hass.states.get(event_entity).state == STATE_UNAVAILABLE


async def test_services_and_scan_interval(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Services reset_outages & forget_known_hosts + intervalle configurable."""
    from .conftest import WAN

    mock_box(aioclient_mock)
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(config_entry, options={CONF_SCAN_INTERVAL: 45})
    await _setup(hass, config_entry)
    coordinator = config_entry.runtime_data
    assert coordinator.update_interval == timedelta(seconds=45)

    # Simule une coupure puis appelle sfr_box_plus.reset_outages.
    aioclient_mock.clear_requests()
    mock_box(aioclient_mock, wan=WAN.replace('status="up"', 'status="down"', 1))
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(_entity(hass, "sensor", "outages_total", config_entry)).state == "1"

    aioclient_mock.clear_requests()
    mock_box(aioclient_mock)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    await hass.services.async_call(
        DOMAIN, SERVICE_RESET_OUTAGES, {"config_entry_id": config_entry.entry_id}, blocking=True
    )
    assert hass.states.get(_entity(hass, "sensor", "outages_total", config_entry)).state == "0"
    assert hass.states.get(_entity(hass, "sensor", "outages_today", config_entry)).state == "0"

    await hass.services.async_call(DOMAIN, SERVICE_FORGET_KNOWN_HOSTS, {}, blocking=True)
    assert coordinator._known == set(coordinator.data.hosts)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, SERVICE_RESET_OUTAGES, {"config_entry_id": "nonexistent"}, blocking=True
        )


async def test_remove_device_and_cleanup_stores(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Suppression d'appareil obsolète autorisée, box protégée, et stores nettoyés."""
    mock_box(aioclient_mock)
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, options={CONF_TRACKED: ["aa:bb:cc:00:00:01", "aa:bb:cc:00:00:04"]}
    )
    await _setup(hass, config_entry)
    # Home Assistant ne crée plus d'appareil pour un device_tracker : on simule
    # ceux qu'une autre source aurait rattachés à l'intégration.
    dev_reg = dr.async_get(hass)
    for mac in ("aa:bb:cc:00:00:01", "aa:bb:cc:00:00:04"):
        dev_reg.async_get_or_create(
            config_entry_id=config_entry.entry_id,
            connections={(dr.CONNECTION_NETWORK_MAC, mac)},
        )
    devices = dr.async_entries_for_config_entry(dev_reg, config_entry.entry_id)

    def _by_mac(mac: str) -> dr.DeviceEntry:
        return next(d for d in devices if (dr.CONNECTION_NETWORK_MAC, mac) in d.connections)

    box_device = next(d for d in devices if (DOMAIN, config_entry.unique_id) in d.identifiers)
    assert not await async_remove_config_entry_device(hass, config_entry, box_device)

    online_dev = _by_mac("aa:bb:cc:00:00:01")
    offline_dev = _by_mac("aa:bb:cc:00:00:04")
    assert not await async_remove_config_entry_device(hass, config_entry, online_dev)
    assert await async_remove_config_entry_device(hass, config_entry, offline_dev)

    with patch("custom_components.sfr_box_plus.Store.async_remove") as mock_remove:
        await async_remove_entry(hass, config_entry)
    assert mock_remove.call_count == 2


async def test_tracker_device_keeps_its_name(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Le traceur décrit son appareil, et ne remplace pas un nom déjà connu par l'adresse MAC."""
    if not TRACKER_HAS_DEVICE:
        pytest.skip("les traceurs n'ont pas d'appareil avant Home Assistant 2026.11")
    mock_box(aioclient_mock)
    unseen = "aa:bb:cc:00:00:77"
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, options={CONF_TRACKED: ["aa:bb:cc:00:00:01"]}
    )
    await _setup(hass, config_entry)
    entity_id = er.async_get(hass).async_get_entity_id(
        "device_tracker", DOMAIN, "aa:bb:cc:00:00:01"
    )
    entry = er.async_get(hass).async_get(entity_id)
    device = dr.async_get(hass).async_get(entry.device_id)
    assert (dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:00:00:01") in device.connections
    assert device.name == config_entry.runtime_data.data.hosts["aa:bb:cc:00:00:01"].name

    coordinator = config_entry.runtime_data
    assert SfrDeviceTracker(coordinator, unseen).device_info.name == unseen.upper()
    dr.async_get(hass).async_get_or_create(
        config_entry_id=config_entry.entry_id,
        connections={(dr.CONNECTION_NETWORK_MAC, unseen)},
        name="Imprimante",
    )
    assert SfrDeviceTracker(coordinator, unseen).device_info == DeviceInfo(
        connections={(dr.CONNECTION_NETWORK_MAC, unseen)}
    )


async def test_dsl_and_real_voip_sensors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Capteurs xDSL et VoIP réel créés (désactivés par défaut) sur box compatible."""
    mock_box(
        aioclient_mock,
        system=SYSTEM.replace('net_infra="ftth"', 'net_infra="vdsl"'),
        ftth=METHOD_NOT_FOUND,
        dsl=DSL,
        voip=VOIP_FTTH,
    )
    await _setup(hass, config_entry)
    registry = er.async_get(hass)
    for key in (
        "dsl_rate_down",
        "dsl_rate_up",
        "dsl_noise_down",
        "dsl_attenuation_down",
        "voip_status",
    ):
        entity_id = registry.async_get_entity_id(
            "sensor", DOMAIN, f"{config_entry.unique_id}_{key}"
        )
        assert entity_id is not None, key
        entry = registry.async_get(entity_id)
        assert entry is not None and entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
