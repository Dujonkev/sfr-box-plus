"""Diagnostics SFR Box Plus (données personnelles masquées)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import SfrBoxConfigEntry
from .const import CONF_TOKEN

TO_REDACT = {
    CONF_TOKEN,
    "serial_number",
    "mac_addr",
    "ip_addr",
    "ipv6_addr",
    "refclient",
    "idur",
    "unique_id",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SfrBoxConfigEntry
) -> dict[str, Any]:
    """Diagnostics de l'entrée."""
    data = entry.runtime_data.data
    hosts = list(data.hosts.values())
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "system": async_redact_data(data.system, TO_REDACT),
        "wan": async_redact_data(data.wan, TO_REDACT),
        "ftth": data.ftth,
        "authenticated": data.authenticated,
        "hosts": {
            "total": len(hosts),
            "online": sum(h.online for h in hosts),
            # Pas de noms, MAC ni IP : seulement les types de connexion.
            "by_connection": {
                c: sum(h.connection == c for h in hosts)
                for c in ("wifi_2_4", "wifi_5", "ethernet", "unknown")
            },
            "sample_fields": sorted(asdict(hosts[0])) if hosts else [],
        },
    }
