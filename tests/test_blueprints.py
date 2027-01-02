"""Tests automatisés des blueprints SFR Box Plus dans Home Assistant."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
import shutil
from types import SimpleNamespace
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    async_fire_time_changed,
    mock_integration,
    mock_platform,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from homeassistant.components import automation
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    template,
)
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.sfr_box_plus.const import CONF_TOKEN, DOMAIN

from .conftest import BOX_MAC, HOST, WAN, mock_box

REPO_BLUEPRINTS = Path(__file__).resolve().parents[1] / "blueprints" / "automation" / DOMAIN


def _install_blueprints(hass: HomeAssistant) -> None:
    """Copie les blueprints du dépôt dans le dossier config de Home Assistant."""
    target = Path(hass.config.path("blueprints", "automation", DOMAIN))
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(REPO_BLUEPRINTS, target)


@pytest.fixture
async def mobile_notifications(
    hass: HomeAssistant,
) -> AsyncIterator[tuple[str, list[dict[str, Any]]]]:
    """Simule un appareil mobile_app enregistré et capture ses notifications."""
    sent: list[dict[str, Any]] = []

    async def _validate_action_config(_hass: HomeAssistant, config: dict[str, Any]) -> dict[str, Any]:
        validated = dict(config)
        for key in ("message", "title"):
            if key in validated:
                validated[key] = cv.template(validated[key])
        if "data" in validated:
            validated["data"] = cv.template_complex(validated["data"])
        return validated

    async def _call_action_from_config(
        _hass: HomeAssistant,
        config: dict[str, Any],
        variables: dict[str, Any],
        _context: Context | None,
    ) -> None:
        payload: dict[str, Any] = {"device_id": config["device_id"]}
        for key in ("title", "message"):
            if key in config:
                raw = config[key].template if isinstance(config[key], template.Template) else str(config[key])
                payload[key] = template.Template(raw, _hass).async_render(
                    variables, parse_result=False
                )
        if "data" in config:
            payload["data"] = template.render_complex(config["data"], variables)
        sent.append(payload)

    mock_integration(hass, MockModule("mobile_app"))
    mock_platform(
        hass,
        "mobile_app.device_action",
        SimpleNamespace(
            async_validate_action_config=_validate_action_config,
            async_call_action_from_config=_call_action_from_config,
        ),
    )

    phone_entry = MockConfigEntry(domain="mobile_app", title="Mon téléphone")
    phone_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=phone_entry.entry_id,
        identifiers={("mobile_app", "phone_1")},
        name="Mon téléphone",
    )

    async def _handle_notify(call: ServiceCall) -> None:
        sent.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_test_phone", _handle_notify)
    yield device.id, sent
    if hass.services.has_service(automation.DOMAIN, "turn_off"):
        await hass.services.async_call(
            automation.DOMAIN, "turn_off", {"entity_id": "all"}, blocking=True
        )
        await hass.async_block_till_done()


async def _setup_automations(hass: HomeAssistant, configs: list[dict[str, Any]]) -> None:
    """Charge une ou plusieurs automatisations basées sur nos blueprints."""
    _install_blueprints(hass)
    assert await async_setup_component(hass, automation.DOMAIN, {automation.DOMAIN: configs})
    await hass.async_block_till_done()


async def test_blueprint_mode_nuit_leds(hass: HomeAssistant) -> None:
    """#16 : mode_nuit_leds.yaml se charge (id 'off'/'on' textuels) et pilote les LEDs."""
    await hass.config.async_set_time_zone("UTC")
    base = dt_util.utcnow().replace(microsecond=0)
    off_at = base + timedelta(minutes=2)
    on_at = base + timedelta(minutes=4)

    calls: list[tuple[str, Any]] = []

    async def _switch_handler(call: ServiceCall) -> None:
        calls.append((call.service, call.data.get("entity_id")))

    hass.services.async_register("switch", "turn_off", _switch_handler)
    hass.services.async_register("switch", "turn_on", _switch_handler)
    hass.states.async_set("switch.sfr_box_leds", "on")

    await _setup_automations(
        hass,
        [
            {
                "id": "mode_nuit",
                "alias": "Mode nuit LEDs",
                "use_blueprint": {
                    "path": f"{DOMAIN}/mode_nuit_leds.yaml",
                    "input": {
                        "leds_switch": "switch.sfr_box_leds",
                        "heure_extinction": off_at.strftime("%H:%M:%S"),
                        "heure_allumage": on_at.strftime("%H:%M:%S"),
                    },
                },
            }
        ],
    )

    state = hass.states.get("automation.mode_nuit_leds")
    assert state is not None and state.state == STATE_ON

    async_fire_time_changed(hass, off_at + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert len(calls) == 1 and calls[0][0] == "turn_off"

    calls.clear()
    async_fire_time_changed(hass, on_at + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert len(calls) == 1 and calls[0][0] == "turn_on"

    await hass.services.async_call(
        automation.DOMAIN, "turn_off", {"entity_id": "all"}, blocking=True
    )
    await hass.async_block_till_done()


async def test_blueprint_alerte_sante_cgnat_optional_empty_and_filled(
    hass: HomeAssistant,
    mobile_notifications: tuple[str, list[dict[str, Any]]],
) -> None:
    """#17 : alerte_sante_cgnat.yaml fonctionne sans capteur CGNAT (facultatif) et avec."""
    phone_id, notifications = mobile_notifications
    hass.states.async_set("sensor.sfr_box_sante", "95")
    hass.states.async_set("sensor.sfr_box_sante_autre", "95")
    hass.states.async_set("binary_sensor.sfr_box_cgnat", "off")

    await _setup_automations(
        hass,
        [
            {
                "id": "sante_sans_cgnat",
                "alias": "Santé sans CGNAT",
                "use_blueprint": {
                    "path": f"{DOMAIN}/alerte_sante_cgnat.yaml",
                    "input": {
                        "health_sensor": "sensor.sfr_box_sante",
                        "seuil_sante": 70,
                        "notify_device": phone_id,
                    },
                },
            },
            {
                "id": "sante_avec_cgnat",
                "alias": "Santé avec CGNAT",
                "use_blueprint": {
                    "path": f"{DOMAIN}/alerte_sante_cgnat.yaml",
                    "input": {
                        "health_sensor": "sensor.sfr_box_sante_autre",
                        "cgnat_sensor": "binary_sensor.sfr_box_cgnat",
                        "seuil_sante": 70,
                        "notify_device": phone_id,
                    },
                },
            },
        ],
    )

    for entity_id in ("automation.sante_sans_cgnat", "automation.sante_avec_cgnat"):
        state = hass.states.get(entity_id)
        assert state is not None and state.state == STATE_ON

    # Baisse du score de santé pendant plus de 5 minutes sur l'automatisation sans CGNAT.
    hass.states.async_set("sensor.sfr_box_sante", "55")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=5, seconds=5))
    await hass.async_block_till_done()

    assert len(notifications) == 1
    assert "55" in notifications[0]["message"]

    # Détection CGNAT pendant plus de 2 minutes sur la seconde automatisation.
    notifications.clear()
    hass.states.async_set("binary_sensor.sfr_box_cgnat", "on")
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=2, seconds=5))
    await hass.async_block_till_done()

    assert len(notifications) == 1
    assert "CGNAT" in notifications[0]["title"]


async def test_blueprint_changement_ip_wan_direct_and_through_unknown(
    hass: HomeAssistant,
    mobile_notifications: tuple[str, list[dict[str, Any]]],
) -> None:
    """#18 : changement_ip_wan.yaml notifie même si l'IP transite par unknown/unavailable."""
    phone_id, notifications = mobile_notifications
    hass.states.async_set("sensor.sfr_box_wan_ip", "unknown")

    await _setup_automations(
        hass,
        [
            {
                "id": "wan_ip_change",
                "alias": "Changement IP WAN",
                "use_blueprint": {
                    "path": f"{DOMAIN}/changement_ip_wan.yaml",
                    "input": {
                        "wan_ip": "sensor.sfr_box_wan_ip",
                        "notify_device": phone_id,
                    },
                },
            }
        ],
    )
    state = hass.states.get("automation.changement_ip_wan")
    assert state is not None and state.state == STATE_ON

    # Démarrage (unknown -> 1.1.1.1) : aucune fausse alerte.
    hass.states.async_set("sensor.sfr_box_wan_ip", "1.1.1.1")
    await hass.async_block_till_done()
    assert notifications == []

    # Coupure passant par unknown puis retour sur une NOUVELLE IP (1.1.1.1 -> unknown -> 2.2.2.2).
    hass.states.async_set("sensor.sfr_box_wan_ip", "unknown")
    for _ in range(5):
        await asyncio.sleep(0)
    assert notifications == []

    hass.states.async_set("sensor.sfr_box_wan_ip", "2.2.2.2")
    await hass.async_block_till_done()
    assert len(notifications) == 1
    assert "1.1.1.1 → 2.2.2.2" in notifications[0]["message"]

    # Coupure passant par unknown et unavailable puis retour sur la MÊME IP : pas d'alerte.
    notifications.clear()
    hass.states.async_set("sensor.sfr_box_wan_ip", "unknown")
    for _ in range(5):
        await asyncio.sleep(0)
    hass.states.async_set("sensor.sfr_box_wan_ip", "unavailable")
    for _ in range(5):
        await asyncio.sleep(0)
    hass.states.async_set("sensor.sfr_box_wan_ip", "2.2.2.2")
    await hass.async_block_till_done()
    assert notifications == []

    # Changement direct (2.2.2.2 -> 3.3.3.3) : notifié immédiatement.
    hass.states.async_set("sensor.sfr_box_wan_ip", "3.3.3.3")
    await hass.async_block_till_done()
    assert len(notifications) == 1
    assert "2.2.2.2 → 3.3.3.3" in notifications[0]["message"]


async def test_blueprint_redemarrage_auto_unpaired(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mobile_notifications: tuple[str, list[dict[str, Any]]],
) -> None:
    """#19 : redemarrage_auto.yaml n'annonce pas un redémarrage si la box n'est pas appairée."""
    phone_id, notifications = mobile_notifications
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=BOX_MAC,
        data={"host": HOST, CONF_TOKEN: None},
    )
    mock_box(aioclient_mock)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    reg = er.async_get(hass)
    internet_entity = reg.async_get_entity_id("binary_sensor", DOMAIN, f"{BOX_MAC}_internet")
    reboot_entity = reg.async_get_entity_id("button", DOMAIN, f"{BOX_MAC}_reboot")
    assert internet_entity and reboot_entity
    assert hass.states.get(reboot_entity).state == STATE_UNAVAILABLE

    await _setup_automations(
        hass,
        [
            {
                "id": "auto_reboot",
                "alias": "Redémarrage auto",
                "use_blueprint": {
                    "path": f"{DOMAIN}/redemarrage_auto.yaml",
                    "input": {
                        "internet": internet_entity,
                        "reboot_button": reboot_entity,
                        "outage_for": {"minutes": 10},
                        "min_hours_between": 2,
                        "notify_device": phone_id,
                    },
                },
            }
        ],
    )
    assert hass.states.get("automation.redemarrage_auto").state == STATE_ON

    # Simule une coupure WAN de plus de 10 min puis le retour d'internet sur box non appairée.
    coordinator = entry.runtime_data
    aioclient_mock.clear_requests()
    mock_box(aioclient_mock, wan=WAN.replace('status="up"', 'status="down"', 1))
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=10, seconds=5))
    for _ in range(10):
        await asyncio.sleep(0)

    aioclient_mock.clear_requests()
    mock_box(aioclient_mock)
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    reboot_calls = [
        c for c in aioclient_mock.mock_calls if c[1].query.get("method") == "system.reboot"
    ]
    assert reboot_calls == []
    assert len(notifications) == 1
    assert "Box redémarrée" not in notifications[0]["title"]
    assert "Redémarrage impossible" in notifications[0]["title"]


async def test_blueprint_redemarrage_auto_paired_box(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    mobile_notifications: tuple[str, list[dict[str, Any]]],
) -> None:
    """Cas nominal : box appairée -> system.reboot appelé et notification de redémarrage."""
    phone_id, notifications = mobile_notifications
    mock_box(aioclient_mock)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    reg = er.async_get(hass)
    internet_entity = reg.async_get_entity_id("binary_sensor", DOMAIN, f"{BOX_MAC}_internet")
    reboot_entity = reg.async_get_entity_id("button", DOMAIN, f"{BOX_MAC}_reboot")
    assert internet_entity and reboot_entity

    await _setup_automations(
        hass,
        [
            {
                "id": "auto_reboot_paired",
                "alias": "Redémarrage auto appairé",
                "use_blueprint": {
                    "path": f"{DOMAIN}/redemarrage_auto.yaml",
                    "input": {
                        "internet": internet_entity,
                        "reboot_button": reboot_entity,
                        "outage_for": {"minutes": 10},
                        "min_hours_between": 2,
                        "notify_device": phone_id,
                    },
                },
            }
        ],
    )

    coordinator = config_entry.runtime_data
    aioclient_mock.clear_requests()
    mock_box(aioclient_mock, wan=WAN.replace('status="up"', 'status="down"', 1))
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=10, seconds=5))
    for _ in range(10):
        await asyncio.sleep(0)

    reboot_calls = [
        c for c in aioclient_mock.mock_calls if c[1].query.get("method") == "system.reboot"
    ]
    assert len(reboot_calls) == 1

    aioclient_mock.clear_requests()
    mock_box(aioclient_mock)
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert len(notifications) == 1
    assert "Box redémarrée, internet est revenu" in notifications[0]["title"]


async def test_all_remaining_blueprints_load(
    hass: HomeAssistant,
    mobile_notifications: tuple[str, list[dict[str, Any]]],
) -> None:
    """Tous les autres blueprints du dépôt se chargent sans erreur dans Home Assistant."""
    phone_id, _ = mobile_notifications
    hass.states.async_set("binary_sensor.sfr_box_internet", "on")
    hass.states.async_set("sensor.sfr_box_temperature", "42.0")
    hass.states.async_set("event.sfr_box_nouvel_appareil", "unknown")
    hass.states.async_set("device_tracker.telephone", "home")

    await _setup_automations(
        hass,
        [
            {
                "id": "bp_alerte_box",
                "alias": "BP Alerte Box",
                "use_blueprint": {
                    "path": f"{DOMAIN}/alerte_box.yaml",
                    "input": {
                        "internet": "binary_sensor.sfr_box_internet",
                        "temperature": "sensor.sfr_box_temperature",
                        "notify": "notify.mobile_app_test_phone",
                    },
                },
            },
            {
                "id": "bp_alerte_lumineuse",
                "alias": "BP Alerte Lumineuse",
                "use_blueprint": {
                    "path": f"{DOMAIN}/coupure_alerte_lumineuse.yaml",
                    "input": {
                        "internet": "binary_sensor.sfr_box_internet",
                    },
                },
            },
            {
                "id": "bp_nouvel_appareil",
                "alias": "BP Nouvel Appareil",
                "use_blueprint": {
                    "path": f"{DOMAIN}/nouvel_appareil.yaml",
                    "input": {
                        "event_entity": "event.sfr_box_nouvel_appareil",
                        "notify_device": phone_id,
                    },
                },
            },
            {
                "id": "bp_presence_appareil",
                "alias": "BP Presence Appareil",
                "use_blueprint": {
                    "path": f"{DOMAIN}/presence_appareil.yaml",
                    "input": {
                        "tracker": "device_tracker.telephone",
                        "notify_device": phone_id,
                    },
                },
            },
        ],
    )

    for slug in (
        "bp_alerte_box",
        "bp_alerte_lumineuse",
        "bp_nouvel_appareil",
        "bp_presence_appareil",
    ):
        state = hass.states.get(f"automation.{slug}")
        assert state is not None and state.state == STATE_ON, slug
