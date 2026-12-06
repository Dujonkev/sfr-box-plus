"""Coordinateur SFR Box Plus : interroge la box toutes les 30 secondes."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import BoxData, Host, SfrBoxClient, SfrBoxError
from .const import CONF_TOKEN, DOMAIN, EVENT_NEW_DEVICE, MANUFACTURER, UPDATE_INTERVAL

_LOGGER = logging.getLogger(__name__)


class SfrBoxCoordinator(DataUpdateCoordinator[BoxData]):
    """Récupère les données de la box et surveille la validité du jeton."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialise le coordinateur."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
            config_entry=entry,
        )
        self.client = SfrBoxClient(
            async_get_clientsession(hass),
            entry.data[CONF_HOST],
            entry.data.get(CONF_TOKEN),
        )
        # Options au chargement : sert à ne recharger que si elles changent.
        self.options_snapshot: dict[str, Any] = dict(entry.options)
        # Appareils déjà vus par la box (conservés entre les redémarrages).
        self._store: Store[list[str]] = Store(hass, 1, known_hosts_key(entry.entry_id))
        self._known: set[str] | None = None
        # Appareils apparus lors de la dernière mise à jour.
        self.new_hosts: list[Host] = []

    @property
    def issue_id(self) -> str:
        """Identifiant du problème « box à réappairer »."""
        return f"pairing_lost_{self.config_entry.entry_id}"

    async def _async_update_data(self) -> BoxData:
        had_token = self.client.token is not None
        try:
            data = await self.client.fetch()
        except SfrBoxError as err:
            raise UpdateFailed(str(err)) from err

        if had_token and not data.authenticated:
            # Jeton expiré (redémarrage de la box…) : les données publiques
            # continuent de remonter, on propose simplement de réappairer.
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={**self.config_entry.data, CONF_TOKEN: None},
            )
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self.issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="pairing_lost",
            )
            self.config_entry.async_start_reauth(self.hass)
        elif data.authenticated:
            ir.async_delete_issue(self.hass, DOMAIN, self.issue_id)
        await self._async_detect_new_hosts(data)
        return data

    async def _async_detect_new_hosts(self, data: BoxData) -> None:
        """Repère les appareils jamais vus et émet un événement pour chacun."""
        self.new_hosts = []
        if self._known is None:
            stored = await self._store.async_load()
            if stored is None:
                # Première fois : tout ce que voit la box est déjà « connu ».
                self._known = set(data.hosts)
                await self._store.async_save(sorted(self._known))
                return
            self._known = set(stored)
        new = [host for mac, host in data.hosts.items() if mac not in self._known]
        if not new:
            return
        self.new_hosts = new
        self._known.update(host.mac for host in new)
        self._store.async_delay_save(lambda: sorted(self._known or ()), 10)
        for host in new:
            _LOGGER.info("Nouvel appareil sur le réseau : %s (%s)", host.name or "?", host.mac)
            self.hass.bus.async_fire(
                EVENT_NEW_DEVICE,
                {
                    "config_entry_id": self.config_entry.entry_id,
                    "mac": host.mac,
                    "name": host.name,
                    "ip": host.ip,
                    "connection": host.connection,
                },
            )

    @property
    def box_mac(self) -> str:
        """Adresse MAC de la box (identifiant unique)."""
        return self.config_entry.unique_id or ""

    @property
    def device_info(self) -> DeviceInfo:
        """Appareil « box » auquel sont rattachées les entités."""
        system = self.data.system if self.data else {}
        return DeviceInfo(
            identifiers={(DOMAIN, self.box_mac)},
            connections={(CONNECTION_NETWORK_MAC, self.box_mac)},
            manufacturer=MANUFACTURER,
            name="SFR Box",
            model=system.get("product_id") or None,
            serial_number=system.get("serial_number") or None,
            sw_version=system.get("version_mainfirmware") or None,
            configuration_url=self.client.base_url,
        )


def known_hosts_key(entry_id: str) -> str:
    """Clé de stockage de la liste des appareils connus."""
    return f"{DOMAIN}.{entry_id}.known_hosts"
