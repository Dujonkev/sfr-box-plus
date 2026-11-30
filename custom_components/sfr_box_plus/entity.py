"""Entité de base SFR Box Plus."""

from __future__ import annotations

from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import SfrBoxCoordinator


class SfrBoxEntity(CoordinatorEntity[SfrBoxCoordinator]):
    """Entité rattachée à l'appareil « box »."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: SfrBoxCoordinator, description: EntityDescription
    ) -> None:
        """Initialise l'entité."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.box_mac}_{description.key}"
        self._attr_device_info = coordinator.device_info
