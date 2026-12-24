"""Diagnostics SFR Box Plus (données personnelles masquées)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import SfrBoxConfigEntry
from .const import CONF_TOKEN, CONF_TRACKED

TO_REDACT = {
    CONF_TOKEN,
    CONF_TRACKED,
    "serial_number",
    "mac_addr",
    "ip_addr",
    "ipv6_addr",
    "refclient",
    "idur",
    "unique_id",
    "ssid",
    "wpa_key",
    "wep_key",
    "key",
    "password",
    "phone_number",
    "number",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SfrBoxConfigEntry
) -> dict[str, Any]:
    """Diagnostics de l'entrée."""
    coordinator = entry.runtime_data
    data = coordinator.data
    hosts = list(data.hosts.values())
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "system": async_redact_data(data.system, TO_REDACT),
        "wan": async_redact_data(data.wan, TO_REDACT),
        "ftth": data.ftth,
        "dsl": data.dsl,
        "wlan": async_redact_data(data.wlan, TO_REDACT),
        "voip": async_redact_data(data.voip, TO_REDACT),
        "outages": dict(coordinator.outages) if coordinator.outages else {},
        "traffic": asdict(coordinator.traffic.data) if coordinator.traffic.data else None,
        "authenticated": data.authenticated,
        "hosts": {
            "total": len(hosts),
            "online": sum(h.online for h in hosts),
            # Pas de noms, MAC ni IP : seulement les types de connexion.
            "by_connection": {
                c: sum(h.connection == c for h in hosts)
                for c in ("wifi_2_4", "wifi_5", "ethernet", "unknown")
            },
            # Interfaces brutes de la box (wlan0, wlan1, lan1…) des appareils en ligne :
            # sert à vérifier la répartition 2,4 / 5 GHz selon le modèle de box.
            "online_by_iface": {
                iface: sum(h.online and h.iface == iface for h in hosts)
                for iface in sorted({h.iface for h in hosts})
            },
            "sample_fields": sorted(asdict(hosts[0])) if hosts else [],
        },
    }
