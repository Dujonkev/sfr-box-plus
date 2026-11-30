"""SFR Box Plus : intégration locale des box SFR, appairage par bouton WPS."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN
from .coordinator import SfrBoxCoordinator

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.DEVICE_TRACKER,
    Platform.SENSOR,
]

type SfrBoxConfigEntry = ConfigEntry[SfrBoxCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: SfrBoxConfigEntry) -> bool:
    """Configure une box SFR."""
    coordinator = SfrBoxCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: SfrBoxConfigEntry) -> None:
    """Recharge l'intégration quand les options changent."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SfrBoxConfigEntry) -> bool:
    """Décharge l'intégration."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: SfrBoxConfigEntry) -> None:
    """Nettoie le problème « réappairage » éventuel."""
    ir.async_delete_issue(hass, DOMAIN, f"pairing_lost_{entry.entry_id}")
