"""Interrupteur Wi-Fi de la box (nécessite l'appairage)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SfrBoxConfigEntry
from .api import SfrBoxAuthError, SfrBoxError
from .const import DOMAIN
from .entity import SfrBoxEntity

PARALLEL_UPDATES = 1

WIFI = SwitchEntityDescription(
    key="wifi", translation_key="wifi", entity_category=EntityCategory.CONFIG
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SfrBoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée l'interrupteur Wi-Fi (reste indisponible tant que la box n'est pas appairée)."""
    async_add_entities([SfrWifiSwitch(entry.runtime_data, WIFI)])


class SfrWifiSwitch(SfrBoxEntity, SwitchEntity):
    """Active / coupe le Wi-Fi (attention : coupe aussi les appareils Wi-Fi de HA)."""

    @property
    def available(self) -> bool:
        """Disponible seulement si la box est appairée et expose l'état Wi-Fi."""
        return (
            super().available
            and self.coordinator.data.authenticated
            and "active" in self.coordinator.data.wlan
        )

    @property
    def is_on(self) -> bool | None:
        active = self.coordinator.data.wlan.get("active")
        if active is None:
            return None
        return active == "on"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        wlan = self.coordinator.data.wlan
        return {key: wlan[key] for key in ("ssid", "channel", "mode") if wlan.get(key)}

    async def _set(self, enabled: bool) -> None:
        try:
            await self.coordinator.client.set_wifi(enabled)
        except SfrBoxAuthError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="not_paired"
            ) from err
        except SfrBoxError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="wifi_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        self.coordinator.data.wlan["active"] = "on" if enabled else "off"
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)
