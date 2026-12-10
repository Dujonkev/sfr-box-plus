"""Capteurs SFR Box Plus."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfElectricPotential,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import SfrBoxConfigEntry
from .api import BoxData, as_int
from .entity import SfrBoxEntity

PARALLEL_UPDATES = 0


def _count(connection: str | None) -> Callable[[BoxData], int]:
    def _value(data: BoxData) -> int:
        return sum(
            1
            for host in data.hosts.values()
            if host.online and (connection is None or host.connection == connection)
        )

    return _value


def _scaled(section: str, key: str, factor: float) -> Callable[[BoxData], float | None]:
    def _value(data: BoxData) -> float | None:
        raw = as_int(getattr(data, section).get(key))
        return None if raw is None else round(raw / factor, 1)

    return _value


@dataclass(frozen=True, kw_only=True)
class SfrSensorDescription(SensorEntityDescription):
    """Description d'un capteur."""

    value_fn: Callable[[BoxData], str | int | float | None]
    # Durée en secondes depuis laquelle l'état dure (convertie en horodatage).
    since: bool = False
    exists_fn: Callable[[BoxData], bool] = lambda _: True


SENSORS: tuple[SfrSensorDescription, ...] = (
    SfrSensorDescription(
        key="connected_devices",
        translation_key="connected_devices",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_count(None),
    ),
    SfrSensorDescription(
        key="wifi_2_4_devices",
        translation_key="wifi_2_4_devices",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_count("wifi_2_4"),
    ),
    SfrSensorDescription(
        key="wifi_5_devices",
        translation_key="wifi_5_devices",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_count("wifi_5"),
    ),
    SfrSensorDescription(
        key="ethernet_devices",
        translation_key="ethernet_devices",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_count("ethernet"),
    ),
    SfrSensorDescription(
        key="wan_ip",
        translation_key="wan_ip",
        value_fn=lambda d: d.wan.get("ip_addr") or None,
    ),
    SfrSensorDescription(
        key="wan_ipv6",
        translation_key="wan_ipv6",
        value_fn=lambda d: d.wan.get("ipv6_addr") or None,
        exists_fn=lambda d: "ipv6_addr" in d.wan,
    ),
    SfrSensorDescription(
        key="wan_connected_since",
        translation_key="wan_connected_since",
        device_class=SensorDeviceClass.TIMESTAMP,
        since=True,
        value_fn=lambda d: as_int(d.wan.get("uptime")),
    ),
    SfrSensorDescription(
        key="last_boot",
        translation_key="last_boot",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        since=True,
        value_fn=lambda d: as_int(d.system.get("uptime")),
    ),
    SfrSensorDescription(
        key="temperature",
        translation_key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_scaled("system", "temperature", 1000),
        exists_fn=lambda d: as_int(d.system.get("temperature")) is not None,
    ),
    SfrSensorDescription(
        key="power_voltage",
        translation_key="power_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=_scaled("system", "alimvoltage", 1000),
        exists_fn=lambda d: as_int(d.system.get("alimvoltage")) is not None,
    ),
    SfrSensorDescription(
        key="net_infra",
        translation_key="net_infra",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.system.get("net_infra") or None,
    ),
)


@dataclass(frozen=True, kw_only=True)
class SfrOutageDescription(SensorEntityDescription):
    """Capteur de l'historique des coupures."""

    value_fn: Callable[[dict], int | float | datetime | None]


def _ts(value: str | None) -> datetime | None:
    return dt_util.parse_datetime(value) if value else None


OUTAGE_SENSORS: tuple[SfrOutageDescription, ...] = (
    SfrOutageDescription(
        key="outages_today",
        translation_key="outages_today",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s["today"],
    ),
    SfrOutageDescription(
        key="outages_total",
        translation_key="outages_total",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda s: s["total"],
    ),
    SfrOutageDescription(
        key="last_outage",
        translation_key="last_outage",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda s: _ts(s["last_start"]),
    ),
    SfrOutageDescription(
        key="last_outage_duration",
        translation_key="last_outage_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        value_fn=lambda s: s["last_duration"],
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SfrBoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée les capteurs."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(
                SfrSensor(coordinator, description)
                for description in SENSORS
                if description.exists_fn(coordinator.data)
            ),
            *(SfrOutageSensor(coordinator, description) for description in OUTAGE_SENSORS),
        ]
    )


class SfrSensor(SfrBoxEntity, SensorEntity):
    """Capteur de la box."""

    entity_description: SfrSensorDescription
    _since: datetime | None = None

    @property
    def native_value(self) -> str | int | float | datetime | None:
        """Valeur du capteur."""
        value = self.entity_description.value_fn(self.coordinator.data)
        if not self.entity_description.since:
            return value
        if not isinstance(value, int):
            return None
        since = (dt_util.utcnow() - timedelta(seconds=value)).replace(microsecond=0)
        # Évite de « bouger » d'une seconde à chaque mise à jour.
        if self._since is None or abs((since - self._since).total_seconds()) > 60:
            self._since = since
        return self._since


class SfrOutageSensor(SfrBoxEntity, SensorEntity):
    """Historique des coupures internet."""

    entity_description: SfrOutageDescription

    @property
    def native_value(self) -> int | float | datetime | None:
        stats = self.coordinator.outages
        return self.entity_description.value_fn(stats) if stats else None

    @property
    def extra_state_attributes(self) -> dict[str, str | None] | None:
        if self.entity_description.key != "last_outage":
            return None
        stats = self.coordinator.outages or {}
        return {"en_cours_depuis": stats.get("ongoing_since")}
