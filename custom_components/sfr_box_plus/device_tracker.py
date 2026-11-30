"""Suivi de présence des appareils connectés à la box."""

from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import ScannerEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SfrBoxConfigEntry
from .api import Host
from .const import CONF_TRACK_NEW, CONF_TRACKED, DOMAIN
from .coordinator import SfrBoxCoordinator

PARALLEL_UPDATES = 0


def _known_elsewhere(hass: HomeAssistant, entry_id: str, mac: str) -> bool:
    """Vrai si l'appareil existe déjà dans HA via une autre intégration."""
    device = dr.async_get(hass).async_get_device(
        connections={(dr.CONNECTION_NETWORK_MAC, mac)}
    )
    return device is not None and any(e != entry_id for e in device.config_entries)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SfrBoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée un traceur pour les appareils choisis ou déjà connus de HA.

    Pour ne pas créer des dizaines d'appareils vides, un traceur n'est ajouté
    que si l'appareil est coché dans les options, déjà connu d'une autre
    intégration (même MAC), ou si « suivre tous les appareils » est activé.
    """
    coordinator = entry.runtime_data
    track_all = entry.options.get(CONF_TRACK_NEW, False)
    selected = {mac.lower() for mac in entry.options.get(CONF_TRACKED, [])}

    def wanted(mac: str) -> bool:
        return track_all or mac in selected or _known_elsewhere(hass, entry.entry_id, mac)

    # Nettoyage : traceurs (et appareils vides) qui ne sont plus voulus.
    ent_reg = er.async_get(hass)
    tracked: set[str] = set()
    for reg in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if reg.domain != "device_tracker":
            continue
        if wanted(reg.unique_id):
            tracked.add(reg.unique_id)
        else:
            ent_reg.async_remove(reg.entity_id)
    dev_reg = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
        if (DOMAIN, coordinator.box_mac) in device.identifiers:
            continue
        if not er.async_entries_for_device(ent_reg, device.id, include_disabled_entities=True):
            dev_reg.async_update_device(device.id, remove_config_entry_id=entry.entry_id)

    if tracked:
        async_add_entities(SfrDeviceTracker(coordinator, mac) for mac in tracked)

    @callback
    def _add_new() -> None:
        new = [mac for mac in coordinator.data.hosts if mac not in tracked and wanted(mac)]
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
    def entity_registry_enabled_default(self) -> bool:
        """Activé : seuls les appareils voulus reçoivent un traceur."""
        return True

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
