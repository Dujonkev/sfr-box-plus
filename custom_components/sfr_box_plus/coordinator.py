"""Coordinateur SFR Box Plus : interroge la box toutes les 30 secondes."""

from __future__ import annotations

from datetime import datetime, timedelta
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
from homeassistant.util import dt as dt_util

from .api import BoxData, Host, SfrBoxClient, SfrBoxError, as_int
from .const import (
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    EVENT_NEW_DEVICE,
    MANUFACTURER,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .outages import MAX_HISTORY
from .traffic import TrafficCoordinator

_LOGGER = logging.getLogger(__name__)


class SfrBoxCoordinator(DataUpdateCoordinator[BoxData]):
    """Récupère les données de la box et surveille la validité du jeton."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialise le coordinateur."""
        scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        try:
            interval_s = max(MIN_SCAN_INTERVAL, min(MAX_SCAN_INTERVAL, int(scan_interval)))
        except (TypeError, ValueError):
            interval_s = DEFAULT_SCAN_INTERVAL
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval_s),
            config_entry=entry,
        )
        self.client = SfrBoxClient(
            async_get_clientsession(hass),
            entry.data[CONF_HOST],
            entry.data.get(CONF_TOKEN),
        )
        # Débit internet utilisé (UPnP), relevé à part : son absence ne gêne rien.
        self.traffic = TrafficCoordinator(hass, entry, self.client.base_url)
        # Options au chargement : sert à ne recharger que si elles changent.
        self.options_snapshot: dict[str, Any] = dict(entry.options)
        # Appareils déjà vus par la box (conservés entre les redémarrages).
        self._store: Store[list[str]] = Store(hass, 1, known_hosts_key(entry.entry_id))
        self._known: set[str] | None = None
        self._known_dirty = False
        # Appareils apparus lors de la dernière mise à jour.
        self.new_hosts: list[Host] = []
        # Historique des coupures internet (conservé entre les redémarrages).
        self._outage_store: Store[dict[str, Any]] = Store(hass, 1, outages_key(entry.entry_id))
        self.outages: dict[str, Any] | None = None
        self._outages_dirty = False
        self._last_wan_uptime: int | None = None

    def _known_save_data(self) -> list[str]:
        self._known_dirty = False
        return sorted(self._known or ())

    def _outage_save_data(self) -> dict[str, Any]:
        self._outages_dirty = False
        return dict(self.outages or {})

    async def async_flush_stores(self) -> None:
        """Force l'écriture des sauvegardes différées avant déchargement."""
        if self._known_dirty and self._known is not None:
            self._known_dirty = False
            await self._store.async_save(sorted(self._known))
        if self._outages_dirty and self.outages is not None:
            self._outages_dirty = False
            await self._outage_store.async_save(dict(self.outages))

    async def async_reset_outages(self) -> None:
        """Réinitialise l'historique des coupures internet."""
        now = dt_util.utcnow()
        today = dt_util.now().date().isoformat()
        ongoing = (
            now.isoformat()
            if self.data is not None and self.data.wan.get("status") != "up"
            else None
        )
        self.outages = {
            "total": 0,
            "day": today,
            "today": 0,
            "last_start": None,
            "last_duration": None,
            "ongoing_since": ongoing,
            "since": now.isoformat(),
            "history": [{"start": ongoing, "duration": None, "ongoing": True}] if ongoing else [],
        }
        self._outages_dirty = False
        await self._outage_store.async_save(dict(self.outages))
        self.async_update_listeners()

    async def async_forget_known_hosts(self) -> None:
        """Efface les anciens appareils connus et repart des appareils actuellement vus."""
        self.new_hosts = []
        if self.data is not None:
            self._known = set(self.data.hosts)
            self._known_dirty = False
            await self._store.async_save(sorted(self._known))
        else:
            self._known = None
            self._known_dirty = False
            await self._store.async_remove()

    @property
    def issue_id(self) -> str:
        """Identifiant du problème « box à réappairer »."""
        return f"pairing_lost_{self.config_entry.entry_id}"

    async def _async_update_data(self) -> BoxData:
        self.new_hosts = []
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
            self.config_entry.async_start_reauth(self.hass)
        elif data.authenticated:
            # Nettoie un éventuel ancien problème de réparation d'une version antérieure.
            ir.async_delete_issue(self.hass, DOMAIN, self.issue_id)
        await self._async_detect_new_hosts(data)
        await self._async_track_outages(data)
        return data

    async def _async_track_outages(self, data: BoxData) -> None:
        """Compte les coupures internet : lien WAN tombé, ou box redémarrée."""
        if self.outages is None:
            self.outages = await self._outage_store.async_load() or {
                "total": 0,
                "day": None,
                "today": 0,
                "last_start": None,
                "last_duration": None,
                "ongoing_since": None,
            }
        stats = self.outages
        now = dt_util.utcnow()
        # Sauvegardes d'une version antérieure : le suivi détaillé commence maintenant.
        if "history" not in stats:
            stats["history"] = []
            stats["since"] = now.isoformat()
        today = dt_util.now().date().isoformat()
        if stats["day"] != today:
            stats["day"] = today
            stats["today"] = 0
        changed = False

        def _start(when: datetime) -> None:
            stats["total"] += 1
            stats["today"] += 1
            stats["last_start"] = when.isoformat()
            stats["last_duration"] = None
            stats["history"].append({"start": when.isoformat(), "duration": None})
            del stats["history"][:-MAX_HISTORY]

        up = data.wan.get("status") == "up"
        uptime = as_int(data.wan.get("uptime"))
        if not up and stats["ongoing_since"] is None:
            stats["ongoing_since"] = now.isoformat()
            _start(now)
            stats["history"][-1]["ongoing"] = True
            changed = True
        elif up and stats["ongoing_since"] is not None:
            started = dt_util.parse_datetime(stats["ongoing_since"])
            stats["last_duration"] = round((now - started).total_seconds()) if started else None
            stats["ongoing_since"] = None
            if stats["history"] and stats["history"][-1].pop("ongoing", False):
                stats["history"][-1]["duration"] = stats["last_duration"]
            changed = True
        elif (
            up
            and uptime is not None
            and self._last_wan_uptime is not None
            and uptime + 60 < self._last_wan_uptime
        ):
            # La connexion a redémarré entre deux relevés (box redémarrée…).
            _start(now - timedelta(seconds=uptime))
            changed = True
        if uptime is not None:
            self._last_wan_uptime = uptime
        if changed:
            self._outages_dirty = True
            self._outage_store.async_delay_save(self._outage_save_data, 5)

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
        self._known_dirty = True
        self._store.async_delay_save(self._known_save_data, 10)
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


def outages_key(entry_id: str) -> str:
    """Clé de stockage de l'historique des coupures."""
    return f"{DOMAIN}.{entry_id}.outages"
