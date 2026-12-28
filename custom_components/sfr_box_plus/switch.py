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
LEDS = SwitchEntityDescription(
    key="leds", translation_key="leds", entity_category=EntityCategory.CONFIG
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SfrBoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée les interrupteurs de la box (Wi-Fi et voyants LED)."""
    coordinator = entry.runtime_data
    entities: list[SwitchEntity] = [SfrWifiSwitch(coordinator, WIFI)]
    if "leds_state" in coordinator.data.system:
        entities.append(SfrLedsSwitch(coordinator, LEDS))
    async_add_entities(entities)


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


class SfrLedsSwitch(SfrBoxEntity, SwitchEntity):
    """Active / coupe les voyants LED de la box (mode nuit / éco)."""

    @property
    def available(self) -> bool:
        """Disponible seulement si la box est appairée et expose leds_state."""
        return (
            super().available
            and self.coordinator.data.authenticated
            and "leds_state" in self.coordinator.data.system
        )

    @property
    def is_on(self) -> bool | None:
        state = self.coordinator.data.system.get("leds_state")
        if state is None:
            return None
        return state == "on"

    async def _set(self, enabled: bool) -> None:
        try:
            await self.coordinator.client.set_leds(enabled)
        except SfrBoxAuthError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="not_paired"
            ) from err
        except SfrBoxError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="leds_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        self.coordinator.data.system["leds_state"] = "on" if enabled else "off"
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)
