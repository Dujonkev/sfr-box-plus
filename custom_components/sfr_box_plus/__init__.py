"""SFR Box Plus : intégration locale des box SFR, appairage par bouton WPS."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    issue_registry as ir,
)
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .api import send_wol
from .const import (
    ATTR_BROADCAST,
    ATTR_CONFIG_ENTRY_ID,
    ATTR_MAC,
    DOMAIN,
    SERVICE_FORGET_KNOWN_HOSTS,
    SERVICE_RESET_OUTAGES,
    SERVICE_WAKE_ON_LAN,
)
from .coordinator import SfrBoxCoordinator, known_hosts_key, outages_key
from .frontend import async_register_card

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.DEVICE_TRACKER,
    Platform.EVENT,
    Platform.SENSOR,
    Platform.SWITCH,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SERVICE_SCHEMA = vol.Schema({vol.Optional(ATTR_CONFIG_ENTRY_ID): str})
WOL_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): str,
        vol.Required(ATTR_MAC): str,
        vol.Optional(ATTR_BROADCAST, default="255.255.255.255"): str,
    }
)

type SfrBoxConfigEntry = ConfigEntry[SfrBoxCoordinator]


def _resolve_coordinators(hass: HomeAssistant, entry_id: str | None) -> list[SfrBoxCoordinator]:
    """Renvoie les coordinateurs ciblés par un appel de service."""
    if entry_id is not None:
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_config_entry",
                translation_placeholders={"entry_id": entry_id},
            )
        return [entry.runtime_data]

    entries = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]
    if not entries:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="no_loaded_entry",
        )
    return [entry.runtime_data for entry in entries]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Enregistre les actions et la carte de l'intégration."""
    await async_register_card(hass)

    async def _handle_reset_outages(call: ServiceCall) -> None:
        for coordinator in _resolve_coordinators(hass, call.data.get(ATTR_CONFIG_ENTRY_ID)):
            await coordinator.async_reset_outages()

    async def _handle_forget_known_hosts(call: ServiceCall) -> None:
        for coordinator in _resolve_coordinators(hass, call.data.get(ATTR_CONFIG_ENTRY_ID)):
            await coordinator.async_forget_known_hosts()

    async def _handle_wake_on_lan(call: ServiceCall) -> None:
        raw_target = call.data[ATTR_MAC].strip()
        broadcast = call.data[ATTR_BROADCAST].strip()
        mac = raw_target
        # Autorise aussi le nom d'un appareil connu par la box.
        if ":" not in raw_target and "-" not in raw_target and len(raw_target) != 12:
            lowered = raw_target.lower()
            for coordinator in _resolve_coordinators(hass, call.data.get(ATTR_CONFIG_ENTRY_ID)):
                if coordinator.data is None:
                    continue
                for host in coordinator.data.hosts.values():
                    if host.name and host.name.lower() == lowered:
                        mac = host.mac
                        break
        try:
            await hass.async_add_executor_job(send_wol, mac, broadcast)
        except ValueError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_mac",
                translation_placeholders={"mac": raw_target},
            ) from err

    if not hass.services.has_service(DOMAIN, SERVICE_RESET_OUTAGES):
        hass.services.async_register(
            DOMAIN,
            SERVICE_RESET_OUTAGES,
            _handle_reset_outages,
            schema=SERVICE_SCHEMA,
        )
    if not hass.services.has_service(DOMAIN, SERVICE_FORGET_KNOWN_HOSTS):
        hass.services.async_register(
            DOMAIN,
            SERVICE_FORGET_KNOWN_HOSTS,
            _handle_forget_known_hosts,
            schema=SERVICE_SCHEMA,
        )
    if not hass.services.has_service(DOMAIN, SERVICE_WAKE_ON_LAN):
        hass.services.async_register(
            DOMAIN,
            SERVICE_WAKE_ON_LAN,
            _handle_wake_on_lan,
            schema=WOL_SCHEMA,
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SfrBoxConfigEntry) -> bool:
    """Configure une box SFR."""
    coordinator = SfrBoxCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await coordinator.traffic.async_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: SfrBoxConfigEntry) -> None:
    """Recharge l'intégration quand les options changent.

    L'écouteur est aussi appelé quand le coordinateur efface un jeton expiré :
    dans ce cas on ne recharge pas (le réappairage s'en charge).
    """
    if dict(entry.options) != entry.runtime_data.options_snapshot:
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SfrBoxConfigEntry) -> bool:
    """Décharge l'intégration."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_flush_stores()
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: SfrBoxConfigEntry) -> None:
    """Nettoie le problème « réappairage » et les fichiers de stockage."""
    ir.async_delete_issue(hass, DOMAIN, f"pairing_lost_{entry.entry_id}")
    await Store(hass, 1, known_hosts_key(entry.entry_id)).async_remove()
    await Store(hass, 1, outages_key(entry.entry_id)).async_remove()


async def async_remove_config_entry_device(
    hass: HomeAssistant,
    config_entry: SfrBoxConfigEntry,
    device_entry: dr.DeviceEntry,
) -> bool:
    """Autorise la suppression des appareils suivis obsolètes, pas celle de la box active."""
    coordinator = config_entry.runtime_data
    if (DOMAIN, coordinator.box_mac) in device_entry.identifiers:
        return False
    if coordinator.data is None:
        return True
    online_macs = {mac for mac, host in coordinator.data.hosts.items() if host.online}
    for conn_type, conn_id in device_entry.connections:
        if conn_type == CONNECTION_NETWORK_MAC and conn_id.lower() in online_macs:
            return False
    return True
