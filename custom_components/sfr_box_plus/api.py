"""Client de l'API REST locale des box SFR (/api/1.0/, réponses XML).

Les méthodes publiques (infos box, WAN, fibre, appareils connectés) ne
demandent aucune authentification. Les méthodes privées (redémarrage…)
demandent un jeton, obtenu ici par appui sur le bouton WPS de la box :

1. ``auth.getToken`` renvoie un jeton et la méthode autorisée (``button``) ;
2. ``auth.checkToken`` attend (environ 30 s par appel) que l'on appuie sur le
   bouton : erreur 203 tant que ce n'est pas fait, ``stat="ok"`` ensuite.

Certaines box (NB6, NB6V…) ne proposent pas le bouton : le jeton se valide
alors avec l'identifiant et le mot de passe de l'interface web, envoyés
sous forme d'empreinte HMAC-SHA256 (``auth.checkToken`` avec ``hash``).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import hashlib
import hmac
import ipaddress
import logging
import re
import socket
import time
from typing import Any
import xml.etree.ElementTree as ET

import aiohttp

_LOGGER = logging.getLogger(__name__)

API_PATH = "/api/1.0/"
TIMEOUT = aiohttp.ClientTimeout(total=15)
# auth.checkToken bloque environ 30 s en attendant l'appui sur le bouton.
CHECK_TOKEN_TIMEOUT = aiohttp.ClientTimeout(total=45)
BUTTON_POLL_DELAY = 1.0
_TOKEN_PARAM_RE = re.compile(r"([?&](?:token|hash)=)[^&\s,'\"]+", re.IGNORECASE)

ERR_AUTH_NEEDED = "115"
ERR_INVALID_TOKEN = "201"
ERR_BUTTON_NOT_PUSHED = "203"
AUTH_ERRORS = {ERR_AUTH_NEEDED, ERR_INVALID_TOKEN, "204", "205"}


class SfrBoxError(Exception):
    """Erreur de communication avec la box."""


class SfrBoxAuthError(SfrBoxError):
    """Jeton absent, expiré ou refusé."""


class SfrBoxButtonNotPushed(SfrBoxError):
    """Le bouton de la box n'a pas (encore) été pressé."""


class SfrBoxButtonNotAllowed(SfrBoxError):
    """La box n'autorise pas l'appairage par bouton (identifiant et mot de passe)."""


def auth_hash(token: str, username: str, password: str) -> str:
    """Empreinte attendue par ``auth.checkToken`` pour l'authentification par mot de passe."""

    def _hash(value: str) -> str:
        digest = hashlib.sha256(value.encode()).hexdigest().encode()
        return hmac.new(token.encode(), digest, hashlib.sha256).hexdigest()

    return _hash(username) + _hash(password)


class SfrBoxApiError(SfrBoxError):
    """La box a répondu par une erreur."""

    def __init__(self, method: str, code: str, msg: str) -> None:
        super().__init__(f"{method} : erreur {code} ({msg})")
        self.code = code
        self.msg = msg


@dataclass(slots=True)
class Host:
    """Appareil connu de la box."""

    mac: str
    name: str
    ip: str
    iface: str
    online: bool

    @property
    def connection(self) -> str:
        """``wifi_2_4``, ``wifi_5``, ``ethernet`` ou ``unknown``."""
        iface = self.iface.strip().lower()
        if iface in {"wlan0", "wl0"} or iface.startswith(("wlan0.", "wl0.")):
            return "wifi_2_4"
        if iface.startswith(("wlan", "wl")):
            return "wifi_5"
        if iface.startswith(("lan", "eth")):
            return "ethernet"
        return "unknown"


@dataclass(slots=True)
class BoxData:
    """Instantané des données publiques de la box."""

    system: dict[str, str] = field(default_factory=dict)
    wan: dict[str, str] = field(default_factory=dict)
    ftth: dict[str, str] = field(default_factory=dict)
    dsl: dict[str, str] = field(default_factory=dict)
    hosts: dict[str, Host] = field(default_factory=dict)
    wlan: dict[str, str] = field(default_factory=dict)
    voip: dict[str, str] = field(default_factory=dict)
    authenticated: bool = False


def _format_client_error(err: Exception, token: str | None = None) -> str:
    """Formate une erreur réseau/HTTP sans exposer le jeton WPS."""
    if isinstance(err, aiohttp.ClientResponseError):
        return f"HTTP {err.status} {err.message}".strip()
    if isinstance(err, TimeoutError):
        return "timeout"
    msg = _TOKEN_PARAM_RE.sub(r"\1***", str(err))
    if token:
        msg = msg.replace(token, "***")
    return msg or type(err).__name__


def _parse(method: str, text: str) -> ET.Element:
    """Analyse une réponse XML et lève l'exception adaptée en cas d'erreur."""
    try:
        root = ET.fromstring(text.strip())
    except ET.ParseError as err:
        raise SfrBoxError(f"{method} : réponse illisible") from err
    if root.tag != "rsp":
        raise SfrBoxError(f"{method} : réponse inattendue <{root.tag}>")
    if root.get("stat") == "ok":
        return root
    err = root.find("err")
    code = err.get("code", "") if err is not None else ""
    msg = err.get("msg", "") if err is not None else ""
    if code == ERR_BUTTON_NOT_PUSHED:
        raise SfrBoxButtonNotPushed(msg)
    if code in AUTH_ERRORS:
        raise SfrBoxAuthError(f"{method} : {msg or code}")
    raise SfrBoxApiError(method, code, msg)


class SfrBoxClient:
    """Accès à l'API REST locale d'une box SFR."""

    def __init__(self, session: aiohttp.ClientSession, host: str, token: str | None = None) -> None:
        """Initialise le client (``host`` : IP ou nom, avec ou sans http://)."""
        host = host.strip().rstrip("/")
        if not host.startswith(("http://", "https://")):
            host = f"http://{host}"
        self._base = host
        self._session = session
        self.token = token

    @property
    def base_url(self) -> str:
        """Adresse de l'interface web de la box."""
        return self._base

    async def _call(
        self,
        method: str,
        *,
        token: str | None = None,
        post: bool = False,
        request_timeout: aiohttp.ClientTimeout = TIMEOUT,
        **params: str,
    ) -> ET.Element:
        query = {"method": method, **params}
        if token:
            query["token"] = token
        try:
            async with self._session.request(
                "POST" if post else "GET",
                f"{self._base}{API_PATH}",
                params=query,
                timeout=request_timeout,
            ) as resp:
                resp.raise_for_status()
                text = await resp.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            detail = _format_client_error(err, token)
            if token:
                raise SfrBoxError(f"{method} : box injoignable ({detail})") from None
            raise SfrBoxError(f"{method} : box injoignable ({detail})") from err
        return _parse(method, text)

    async def _private(self, method: str, *, post: bool = False, **params: str) -> ET.Element:
        if not self.token:
            raise SfrBoxAuthError("Box non appairée")
        return await self._call(method, token=self.token, post=post, **params)

    # --- Méthodes publiques -------------------------------------------------

    async def _attrs(self, method: str, tag: str) -> dict[str, str]:
        node = (await self._call(method)).find(tag)
        return dict(node.attrib) if node is not None else {}

    async def system_info(self) -> dict[str, str]:
        """Modèle, MAC, firmware, uptime, température…"""
        return await self._attrs("system.getInfo", "system")

    async def wan_info(self) -> dict[str, str]:
        """État de la connexion internet (IPv4/IPv6)."""
        return await self._attrs("wan.getInfo", "wan")

    async def ftth_info(self) -> dict[str, str]:
        """État du lien fibre (vide si la box n'est pas en fibre)."""
        try:
            return await self._attrs("ftth.getInfo", "ftth")
        except (SfrBoxApiError, SfrBoxAuthError):
            return {}

    async def dsl_info(self) -> dict[str, str]:
        """Statistiques de ligne xDSL (vide si la box n'est pas en xDSL)."""
        try:
            return await self._attrs("dsl.getInfo", "dsl")
        except (SfrBoxApiError, SfrBoxAuthError):
            return {}

    async def hosts(self) -> dict[str, Host]:
        """Appareils connus de la box, indexés par adresse MAC."""
        root = await self._call("lan.getHostsList")
        hosts: dict[str, Host] = {}
        for node in root.iter("host"):
            mac = node.get("mac", "").lower()
            if not mac:
                continue
            hosts[mac] = Host(
                mac=mac,
                name=node.get("name", ""),
                ip=node.get("ip", ""),
                iface=node.get("iface", ""),
                online=node.get("status") == "online",
            )
        return hosts

    async def wlan_info(self) -> dict[str, str]:
        """État du Wi-Fi (``active`` = on/off, canal, SSID) ; vide si non géré.

        Selon le modèle de box, la méthode est publique ou demande le jeton.
        """
        try:
            root = await self._call("wlan.getInfo")
        except SfrBoxAuthError:
            if not self.token:
                return {}
            try:
                root = await self._private("wlan.getInfo")
            except SfrBoxError:
                return {}
        except SfrBoxApiError:
            return {}
        node = root.find("wlan")
        if node is None:
            return {}
        info = dict(node.attrib)
        ssid_node = node.find("wl0")
        if ssid_node is not None and ssid_node.get("ssid"):
            info["ssid"] = ssid_node.get("ssid", "")
        return info

    # --- Authentification par bouton --------------------------------------

    async def request_token(self) -> tuple[str, str]:
        """Demande un nouveau jeton. Renvoie ``(jeton, méthodes autorisées)``."""
        auth = (await self._call("auth.getToken")).find("auth")
        if auth is None or not auth.get("token"):
            raise SfrBoxError("auth.getToken : pas de jeton")
        return auth.get("token", ""), auth.get("method", "")

    async def login(self, username: str, password: str) -> str:
        """Valide un nouveau jeton avec l'identifiant et le mot de passe de la box."""
        # On essaie même si la box annonce une autre méthode : elle répondra par une erreur.
        token, _methods = await self.request_token()
        root = await self._call(
            "auth.checkToken", token=token, hash=auth_hash(token, username, password)
        )
        auth = root.find("auth")
        self.token = (auth.get("token") if auth is not None else None) or token
        return self.token

    async def wait_for_button(self, token: str, max_wait: float = 120) -> str:
        """Attend l'appui sur le bouton de la box et renvoie le jeton validé.

        Lève ``TimeoutError`` si personne n'a appuyé dans le délai.
        """
        deadline = time.monotonic() + max_wait
        max_call_timeout = CHECK_TOKEN_TIMEOUT.total or 45.0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            request_timeout = aiohttp.ClientTimeout(total=min(max_call_timeout, remaining))
            try:
                root = await self._call(
                    "auth.checkToken", token=token, request_timeout=request_timeout
                )
            except SfrBoxButtonNotPushed:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError from None
                await asyncio.sleep(min(BUTTON_POLL_DELAY, remaining))
                continue
            except SfrBoxError:
                if time.monotonic() >= deadline:
                    raise TimeoutError from None
                raise
            auth = root.find("auth")
            validated = auth.get("token") if auth is not None else None
            self.token = validated or token
            return self.token

    # --- Méthodes privées ---------------------------------------------------

    async def keepalive(self) -> dict[str, str]:
        """Utilise le jeton pour vérifier qu'il est toujours valide.

        Renvoie les informations VoIP si disponibles, sinon un dictionnaire vide.
        Tolère les erreurs API non liées à l'authentification (ex. box sans VoIP).
        """
        try:
            root = await self._private("voip.getInfo")
        except SfrBoxApiError as err:
            _LOGGER.debug("voip.getInfo indisponible sur cette box : %s", err)
            return {}
        node = root.find("voip")
        return dict(node.attrib) if node is not None else {}

    async def reboot(self) -> None:
        """Redémarre la box."""
        await self._private("system.reboot", post=True)

    async def set_wifi(self, enabled: bool) -> None:
        """Active ou coupe le Wi-Fi de la box."""
        await self._private("wlan.enable" if enabled else "wlan.disable", post=True)

    async def set_leds(self, enabled: bool) -> None:
        """Active ou coupe les voyants LED de la box (mode nuit / éco)."""
        await self._private("system.setLeds", post=True, state="on" if enabled else "off")

    async def start_wps(self) -> None:
        """Lance une session d'appairage client WPS sur le Wi-Fi de la box."""
        await self._private("wlan.startWps", post=True)

    async def fetch(self) -> BoxData:
        """Récupère toutes les données publiques, plus l'état du jeton."""
        system, wan, ftth, hosts = await asyncio.gather(
            self.system_info(),
            self.wan_info(),
            self.ftth_info(),
            self.hosts(),
        )
        data = BoxData(system=system, wan=wan, ftth=ftth, hosts=hosts)
        if self.token:
            try:
                data.voip = await self.keepalive()
            except SfrBoxAuthError:
                _LOGGER.debug("Jeton de la box SFR expiré")
                self.token = None
            else:
                data.authenticated = True
        if system.get("net_infra") != "ftth":
            data.wlan, data.dsl = await asyncio.gather(self.wlan_info(), self.dsl_info())
        else:
            data.wlan = await self.wlan_info()
        return data


def as_int(value: Any) -> int | None:
    """Convertit une valeur de l'API en entier (None si vide ou invalide)."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def as_float(value: Any) -> float | None:
    """Convertit une valeur de l'API en flottant (None si vide ou invalide)."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


_CGNAT_NET = ipaddress.IPv4Network("100.64.0.0/10")


def is_cgnat(ip_str: str | None) -> bool | None:
    """Vrai si l'adresse IPv4 WAN est en plage CGNAT (100.64.0.0/10) ou privée."""
    if not ip_str:
        return None
    try:
        addr = ipaddress.ip_address(ip_str.strip())
    except ValueError:
        return None
    if not isinstance(addr, ipaddress.IPv4Address):
        return False
    return addr in _CGNAT_NET or addr.is_private


def network_health_score(data: BoxData, outages_today: int = 0) -> tuple[int, dict[str, Any]]:
    """Calcule un score de santé réseau (0–100 %) à partir des métriques de la box."""
    score = 0
    wan_up = data.wan.get("status") == "up"
    if wan_up:
        score += 45

    net_infra = (data.system.get("net_infra") or "").lower()
    if net_infra == "ftth":
        link_up = data.ftth.get("status") == "up" if "status" in data.ftth else wan_up
    else:
        link_up = wan_up
    if link_up:
        score += 20

    temp_raw = as_int(data.system.get("temp"))
    temp_c = round(temp_raw / 1000, 1) if temp_raw is not None else None
    if temp_c is None or temp_c < 70:
        score += 15
    elif temp_c < 80:
        score += 8

    if outages_today <= 0:
        score += 15
    elif outages_today == 1:
        score += 7

    cgnat = is_cgnat(data.wan.get("ip_addr"))
    ipv6_up = data.wan.get("status6") == "up"
    if not cgnat:
        score += 5
    elif ipv6_up:
        score += 3

    return min(100, max(0, score)), {
        "wan_up": wan_up,
        "link_up": link_up,
        "temperature_c": temp_c,
        "outages_today": outages_today,
        "cgnat": cgnat,
        "ipv6_up": ipv6_up,
    }


def send_wol(mac: str, broadcast: str = "255.255.255.255", port: int = 9) -> str:
    """Envoie un paquet magique Wake-on-LAN (UDP) à l'adresse MAC donnée."""
    cleaned = re.sub(r"[^0-9a-fA-F]", "", mac)
    if len(cleaned) != 12:
        raise ValueError(f"Adresse MAC invalide : {mac}")
    mac_bytes = bytes.fromhex(cleaned)
    packet = b"\xff" * 6 + mac_bytes * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (broadcast, port))
    return ":".join(cleaned[i : i + 2].lower() for i in range(0, 12, 2))
