"""SFR Box Plus : intégration locale des box SFR, appairage par bouton WPS."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .coordinator import SfrBoxCoordinator, known_hosts_key

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.DEVICE_TRACKER,
    Platform.EVENT,
    Platform.SENSOR,
    Platform.SWITCH,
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
    """Recharge l'intégration quand les options changent.

    L'écouteur est aussi appelé quand le coordinateur efface un jeton expiré :
    dans ce cas on ne recharge pas (le réappairage s'en charge).
    """
    if dict(entry.options) != entry.runtime_data.options_snapshot:
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SfrBoxConfigEntry) -> bool:
    """Décharge l'intégration."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: SfrBoxConfigEntry) -> None:
    """Nettoie le problème « réappairage » et la liste des appareils connus."""
    ir.async_delete_issue(hass, DOMAIN, f"pairing_lost_{entry.entry_id}")
    await Store(hass, 1, known_hosts_key(entry.entry_id)).async_remove()
