"""Coordinateur SFR Box Plus : interroge la box toutes les 30 secondes."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import BoxData, SfrBoxClient, SfrBoxError
from .const import CONF_TOKEN, DOMAIN, MANUFACTURER, UPDATE_INTERVAL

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
        return data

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
