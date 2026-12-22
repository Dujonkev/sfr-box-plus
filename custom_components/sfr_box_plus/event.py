"""Événement « nouvel appareil » : un équipement jamais vu rejoint le réseau."""

from __future__ import annotations

from homeassistant.components.event import EventEntity, EventEntityDescription
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SfrBoxConfigEntry
from .entity import SfrBoxEntity

PARALLEL_UPDATES = 0

NEW_DEVICE = EventEntityDescription(
    key="new_device",
    translation_key="new_device",
    event_types=["new_device"],
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SfrBoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée l'entité événement."""
    async_add_entities([SfrNewDeviceEvent(entry.runtime_data, NEW_DEVICE)])


class SfrNewDeviceEvent(SfrBoxEntity, EventEntity):
    """Se déclenche quand la box voit un appareil pour la première fois."""

    @callback
    def _handle_coordinator_update(self) -> None:
        if not self.coordinator.last_update_success or not self.coordinator.new_hosts:
            super()._handle_coordinator_update()
            return
        for host in self.coordinator.new_hosts:
            self._trigger_event(
                "new_device",
                {
                    "mac": host.mac,
                    "name": host.name,
                    "ip": host.ip,
                    "connection": host.connection,
                },
            )
            self.async_write_ha_state()
