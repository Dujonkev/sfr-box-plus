"""Bouton de redémarrage de la box (nécessite l'appairage)."""

from __future__ import annotations

from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SfrBoxConfigEntry
from .api import SfrBoxAuthError, SfrBoxError
from .const import DOMAIN
from .entity import SfrBoxEntity

PARALLEL_UPDATES = 1

REBOOT = ButtonEntityDescription(
    key="reboot",
    device_class=ButtonDeviceClass.RESTART,
    entity_category=EntityCategory.CONFIG,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SfrBoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée le bouton de redémarrage."""
    async_add_entities([SfrRebootButton(entry.runtime_data, REBOOT)])


class SfrRebootButton(SfrBoxEntity, ButtonEntity):
    """Redémarre la box."""

    @property
    def available(self) -> bool:
        """Disponible seulement si la box est appairée."""
        return super().available and self.coordinator.data.authenticated

    async def async_press(self) -> None:
        """Redémarre la box."""
        try:
            await self.coordinator.client.reboot()
        except SfrBoxAuthError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="not_paired"
            ) from err
        except SfrBoxError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="reboot_failed",
                translation_placeholders={"error": str(err)},
            ) from err
