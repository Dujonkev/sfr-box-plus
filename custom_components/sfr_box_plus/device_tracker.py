"""Suivi de présence des appareils connectés à la box."""

from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import ScannerEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SfrBoxConfigEntry
from .api import Host
from .const import CONF_TRACK_NEW
from .coordinator import SfrBoxCoordinator

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SfrBoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée un tracker par appareil connu de la box."""
    coordinator = entry.runtime_data
    track_new = entry.options.get(CONF_TRACK_NEW, True)

    # Appareils déjà suivis (y compris ceux vus lors d'une session précédente).
    registry = er.async_get(hass)
    tracked: set[str] = {
        reg.unique_id
        for reg in er.async_entries_for_config_entry(registry, entry.entry_id)
        if reg.domain == "device_tracker"
    }
    if tracked:
        async_add_entities(SfrDeviceTracker(coordinator, mac) for mac in tracked)

    @callback
    def _add_new() -> None:
        if not track_new:
            return
        new = [mac for mac in coordinator.data.hosts if mac not in tracked]
        if new:
            tracked.update(new)
            async_add_entities(SfrDeviceTracker(coordinator, mac) for mac in new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class SfrDeviceTracker(CoordinatorEntity[SfrBoxCoordinator], ScannerEntity):
    """Appareil du réseau local, présent quand la box le voit en ligne."""

    def __init__(self, coordinator: SfrBoxCoordinator, mac: str) -> None:
        """Initialise le tracker."""
        super().__init__(coordinator)
        self._mac = mac
        self._attr_unique_id = mac
        self._last: Host | None = coordinator.data.hosts.get(mac)

    @property
    def _host(self) -> Host | None:
        host = self.coordinator.data.hosts.get(self._mac)
        if host is not None:
            self._last = host
        return host

    @property
    def name(self) -> str:
        """Nom de l'appareil tel que connu de la box."""
        host = self._host or self._last
        return (host.name if host and host.name else None) or self._mac.upper()

    @property
    def is_connected(self) -> bool:
        """Présent si la box le voit en ligne."""
        host = self._host
        return bool(host and host.online)

    @property
    def mac_address(self) -> str:
        """Adresse MAC."""
        return self._mac

    @property
    def ip_address(self) -> str | None:
        """Dernière adresse IP connue."""
        host = self._host or self._last
        return host.ip if host and host.ip else None

    @property
    def hostname(self) -> str | None:
        """Nom d'hôte."""
        host = self._host or self._last
        return host.name if host and host.name else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Type de connexion (Wi-Fi 2,4 / 5 GHz, Ethernet) et port."""
        host = self._host or self._last
        if host is None:
            return {}
        return {"connection": host.connection, "interface": host.iface}
