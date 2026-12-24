"""Débit internet utilisé, lu dans les compteurs UPnP de la box.

L'API SFR ne donne pas le trafic. La box le publie par contre en UPnP (passerelle
« InternetGatewayDevice »), sans authentification : total des octets reçus et envoyés.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import logging
import time
from urllib.parse import urljoin
import xml.etree.ElementTree as ET

import aiohttp
from yarl import URL

from homeassistant.components import ssdp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# Les compteurs repassent à zéro tous les 4 Gio : un relevé fréquent évite d'en rater un.
INTERVAL = timedelta(seconds=15)
ROLLOVER = 2**32
# Au-delà, la box a pu redémarrer : on repart d'un nouveau point de départ.
MAX_GAP = 60
# Une lecture ratée arrive quand Home Assistant est très chargé : on patiente un peu.
MAX_FAILURES = 4
TIMEOUT = aiohttp.ClientTimeout(total=10)

GATEWAYS = tuple(f"urn:schemas-upnp-org:device:InternetGatewayDevice:{v}" for v in (2, 1))
SERVICE = "urn:schemas-upnp-org:service:WANCommonInterfaceConfig:"
SOAP = (
    '<?xml version="1.0"?>'
    '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
    's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
    '<u:{action} xmlns:u="{service}"/></s:Body></s:Envelope>'
)


class TrafficError(Exception):
    """Compteurs illisibles."""


@dataclass(slots=True, frozen=True)
class Traffic:
    """Trafic internet de la box."""

    # Octets par seconde ; None tant qu'il n'y a pas deux relevés de suite.
    download: float | None
    upload: float | None
    # Octets comptés depuis le démarrage de l'intégration.
    received: int
    sent: int


def _local(tag: str) -> str:
    return tag.rpartition("}")[2]


def _text(root: ET.Element, name: str) -> str | None:
    for node in root.iter():
        if _local(node.tag) == name:
            return (node.text or "").strip() or None
    return None


def find_control(description: str, location: str) -> tuple[str, str] | None:
    """Adresse de commande et type du service qui donne les compteurs."""
    root = ET.fromstring(description.strip())
    for node in root.iter():
        if _local(node.tag) != "service":
            continue
        kind, path = _text(node, "serviceType"), _text(node, "controlURL")
        if kind and path and kind.startswith(SERVICE):
            url = urljoin(_text(root, "URLBase") or location, path)
            # On n'envoie rien ailleurs qu'à la box.
            return (url, kind) if URL(url).host == URL(location).host else None
    return None


def delta(new: int, old: int) -> int:
    """Octets écoulés entre deux relevés, même si le compteur est repassé à zéro."""
    return new - old if new >= old else new - old + ROLLOVER


class TrafficCoordinator(DataUpdateCoordinator[Traffic | None]):
    """Relève les compteurs ; ``data`` vaut None si la box n'a pas (encore) été vue en UPnP."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, base_url: str) -> None:
        """Initialise le relevé."""
        super().__init__(
            hass, _LOGGER, name=f"{DOMAIN} trafic", update_interval=INTERVAL, config_entry=entry
        )
        self._host = URL(base_url).host
        self._session = async_get_clientsession(hass)
        self._control: tuple[str, str] | None = None
        self._location: str | None = None
        self._failures = 0
        self._last: tuple[float, int, int] | None = None
        self._received = 0
        self._sent = 0

    async def _locate(self) -> tuple[str, str] | None:
        locations = [
            info.ssdp_location
            for kind in GATEWAYS
            for info in await ssdp.async_get_discovery_info_by_st(self.hass, kind)
            if info.ssdp_location and URL(info.ssdp_location).host == self._host
        ]
        # La box disparaît parfois des annonces : on garde sa dernière adresse.
        if self._location and self._location not in locations:
            locations.append(self._location)
        for location in locations:
            async with self._session.get(location, timeout=TIMEOUT) as resp:
                resp.raise_for_status()
                if control := find_control(await resp.text(), location):
                    self._location = location
                    return control
        return None

    async def _counter(self, action: str, field: str) -> int:
        assert self._control is not None
        url, service = self._control
        async with self._session.post(
            url,
            data=SOAP.format(action=action, service=service),
            headers={
                "Content-Type": 'text/xml; charset="utf-8"',
                "SOAPAction": f'"{service}#{action}"',
            },
            timeout=TIMEOUT,
        ) as resp:
            resp.raise_for_status()
            value = _text(ET.fromstring((await resp.text()).strip()), field)
        if value is None:
            raise TrafficError(f"{action} : réponse sans compteur")
        return int(value)

    async def _async_update_data(self) -> Traffic | None:
        try:
            if self._control is None:
                self._control = await self._locate()
                if self._control is None:
                    return None
            received = await self._counter("GetTotalBytesReceived", "NewTotalBytesReceived")
            sent = await self._counter("GetTotalBytesSent", "NewTotalBytesSent")
        except (aiohttp.ClientError, TimeoutError, ET.ParseError, ValueError, TrafficError) as err:
            reason = str(err) or type(err).__name__
            self._failures += 1
            if self.data is None or self._failures < MAX_FAILURES:
                _LOGGER.debug("Compteurs UPnP illisibles : %s", reason)
                return self.data
            # La box a pu redémarrer : son adresse de commande sera relue.
            self._control = None
            raise UpdateFailed(f"Compteurs UPnP illisibles : {reason}") from err
        self._failures = 0
        now = time.monotonic()
        last, self._last = self._last, (now, received, sent)
        download = upload = None
        if last is not None and 0 < (elapsed := now - last[0]) <= MAX_GAP:
            down, up = delta(received, last[1]), delta(sent, last[2])
            self._received += down
            self._sent += up
            download, upload = down / elapsed, up / elapsed
        return Traffic(download, upload, self._received, self._sent)
