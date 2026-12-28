"""Capteurs SFR Box Plus."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS,
    EntityCategory,
    UnitOfDataRate,
    UnitOfElectricPotential,
    UnitOfInformation,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import SfrBoxConfigEntry
from .api import BoxData, as_float, as_int, network_health_score
from .coordinator import SfrBoxCoordinator
from .entity import SfrBoxEntity
from .outages import availability
from .traffic import Traffic, TrafficCoordinator

PARALLEL_UPDATES = 0

NET_INFRA_OPTIONS = ["ftth", "adsl", "vdsl", "gprs", "unknown"]
VOIP_STATUS_OPTIONS = ["up", "down", "disabled", "error", "unknown"]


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


def _lower_or_none(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip().lower()
    return cleaned or None


def _has_real_voip(data: BoxData) -> bool:
    """Vrai si la box renvoie un statut VoIP réel (filtre les valeurs factices Box 8)."""
    if not data.voip.get("status"):
        return False
    return not (
        _lower_or_none(data.system.get("net_infra")) == "ftth"
        and _lower_or_none(data.voip.get("infra")) == "adsl"
    )


def _has_dsl(data: BoxData) -> bool:
    """Vrai si la box remonte des statistiques xDSL valides (débit non nul)."""
    return (as_int(data.dsl.get("rate_down")) or 0) > 0 or (
        as_int(data.dsl.get("rate_up")) or 0
    ) > 0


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
        suggested_display_precision=1,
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
        suggested_display_precision=1,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=_scaled("system", "alimvoltage", 1000),
        exists_fn=lambda d: as_int(d.system.get("alimvoltage")) is not None,
    ),
    SfrSensorDescription(
        key="net_infra",
        translation_key="net_infra",
        device_class=SensorDeviceClass.ENUM,
        options=NET_INFRA_OPTIONS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: _lower_or_none(d.system.get("net_infra")),
    ),
    SfrSensorDescription(
        key="firmware_version",
        translation_key="firmware_version",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.system.get("version_mainfirmware") or None,
        exists_fn=lambda d: bool(d.system.get("version_mainfirmware")),
    ),
    SfrSensorDescription(
        key="wifi_ssid",
        translation_key="wifi_ssid",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.wlan.get("ssid") or None,
        exists_fn=lambda d: bool(d.wlan.get("ssid")),
    ),
    SfrSensorDescription(
        key="wifi_channel",
        translation_key="wifi_channel",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.wlan.get("channel") or None,
        exists_fn=lambda d: bool(d.wlan.get("channel")),
    ),
    SfrSensorDescription(
        key="voip_status",
        translation_key="voip_status",
        device_class=SensorDeviceClass.ENUM,
        options=VOIP_STATUS_OPTIONS,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: _lower_or_none(d.voip.get("status")),
        exists_fn=_has_real_voip,
    ),
    SfrSensorDescription(
        key="dsl_rate_down",
        translation_key="dsl_rate_down",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.KILOBITS_PER_SECOND,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: as_int(d.dsl.get("rate_down")),
        exists_fn=lambda d: _has_dsl(d) and as_int(d.dsl.get("rate_down")) is not None,
    ),
    SfrSensorDescription(
        key="dsl_rate_up",
        translation_key="dsl_rate_up",
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.KILOBITS_PER_SECOND,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: as_int(d.dsl.get("rate_up")),
        exists_fn=lambda d: _has_dsl(d) and as_int(d.dsl.get("rate_up")) is not None,
    ),
    SfrSensorDescription(
        key="dsl_noise_down",
        translation_key="dsl_noise_down",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS,
        suggested_display_precision=1,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: as_float(d.dsl.get("noise_down")),
        exists_fn=lambda d: _has_dsl(d) and as_float(d.dsl.get("noise_down")) is not None,
    ),
    SfrSensorDescription(
        key="dsl_attenuation_down",
        translation_key="dsl_attenuation_down",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS,
        suggested_display_precision=1,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda d: as_float(d.dsl.get("attenuation_down")),
        exists_fn=lambda d: _has_dsl(d) and as_float(d.dsl.get("attenuation_down")) is not None,
    ),
)


@dataclass(frozen=True, kw_only=True)
class SfrOutageDescription(SensorEntityDescription):
    """Capteur de l'historique des coupures."""

    value_fn: Callable[[dict[str, Any]], int | float | datetime | None]


def _ts(value: str | None) -> datetime | None:
    return dt_util.parse_datetime(value) if value else None


def _ongoing_duration(stats: dict[str, Any]) -> int:
    started = _ts(stats.get("ongoing_since"))
    if started is None:
        return 0
    return max(0, round((dt_util.utcnow() - started).total_seconds()))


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
    SfrOutageDescription(
        key="ongoing_outage_duration",
        translation_key="ongoing_outage_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_ongoing_duration,
    ),
    SfrOutageDescription(
        key="availability",
        translation_key="availability",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=2,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: availability(s, dt_util.utcnow()),
    ),
)


@dataclass(frozen=True, kw_only=True)
class SfrTrafficDescription(SensorEntityDescription):
    """Capteur du trafic internet."""

    value_fn: Callable[[Traffic], float | int | None]


RATE_SENSORS: tuple[SfrTrafficDescription, ...] = tuple(
    SfrTrafficDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.BYTES_PER_SECOND,
        suggested_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
        suggested_display_precision=1,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=value_fn,
    )
    for key, value_fn in (
        ("download_rate", lambda t: t.download),
        ("upload_rate", lambda t: t.upload),
    )
)

TOTAL_SENSORS: tuple[SfrTrafficDescription, ...] = tuple(
    SfrTrafficDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.GIGABYTES,
        suggested_display_precision=1,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=value_fn,
    )
    for key, value_fn in (
        ("data_received", lambda t: t.received),
        ("data_sent", lambda t: t.sent),
    )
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
            SfrHealthSensor(coordinator, HEALTH_SENSOR),
        ]
    )

    traffic = coordinator.traffic
    added = False

    @callback
    def _add_traffic() -> None:
        # La box répond en UPnP quelques secondes après le démarrage, ou jamais.
        nonlocal added
        if added or traffic.data is None:
            return
        added = True
        async_add_entities(
            [
                *(SfrRateSensor(coordinator, description) for description in RATE_SENSORS),
                *(SfrTotalSensor(coordinator, description) for description in TOTAL_SENSORS),
            ]
        )

    entry.async_on_unload(traffic.async_add_listener(_add_traffic))
    _add_traffic()


class SfrSensor(SfrBoxEntity, SensorEntity):
    """Capteur de la box."""

    entity_description: SfrSensorDescription
    _since: datetime | None = None

    @property
    def options(self) -> list[str] | None:
        """Options d'un capteur énuméré, en tolérant les valeurs inconnues."""
        base = self.entity_description.options
        if base is None:
            return None
        value = self.native_value
        if isinstance(value, str) and value not in base:
            return [*base, value]
        return list(base)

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

    _unrecorded_attributes = frozenset({"outages"})

    entity_description: SfrOutageDescription

    @property
    def native_value(self) -> int | float | datetime | None:
        stats = self.coordinator.outages
        return self.entity_description.value_fn(stats) if stats else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.key == "availability":
            stats = self.coordinator.outages or {}
            # Les plus récentes d'abord, pour la carte et les modèles.
            return {
                "since": stats.get("since"),
                "outages": list(reversed(stats.get("history", [])))[:10],
            }
        if self.entity_description.key != "last_outage":
            return None
        stats = self.coordinator.outages or {}
        return {"ongoing_since": stats.get("ongoing_since")}


class SfrRateSensor(CoordinatorEntity[TrafficCoordinator], SensorEntity):
    """Débit internet utilisé."""

    _attr_has_entity_name = True
    entity_description: SfrTrafficDescription

    def __init__(self, box: SfrBoxCoordinator, description: SfrTrafficDescription) -> None:
        """Initialise le capteur."""
        super().__init__(box.traffic)
        self.entity_description = description
        self._attr_unique_id = f"{box.box_mac}_{description.key}"
        self._attr_device_info = box.device_info

    @property
    def native_value(self) -> float | int | None:
        """Valeur du capteur."""
        data = self.coordinator.data
        return self.entity_description.value_fn(data) if data else None


class SfrTotalSensor(SfrRateSensor, RestoreSensor):
    """Données échangées, cumul gardé entre les redémarrages."""

    _before = 0

    async def async_added_to_hass(self) -> None:
        """Reprend le cumul précédent."""
        await super().async_added_to_hass()
        last = await self.async_get_last_sensor_data()
        if last is None or last.native_value is None:
            return
        try:
            self._before = int(last.native_value)
        except (TypeError, ValueError):
            return

    @property
    def native_value(self) -> int | None:
        """Cumul en octets."""
        value = super().native_value
        return None if value is None else self._before + int(value)


HEALTH_SENSOR = SensorEntityDescription(
    key="network_health",
    translation_key="network_health",
    native_unit_of_measurement=PERCENTAGE,
    state_class=SensorStateClass.MEASUREMENT,
    entity_category=EntityCategory.DIAGNOSTIC,
)


class SfrHealthSensor(SfrBoxEntity, SensorEntity):
    """Score de santé global du réseau (0–100 %)."""

    @property
    def native_value(self) -> int:
        outages_today = int((self.coordinator.outages or {}).get("today") or 0)
        score, _ = network_health_score(self.coordinator.data, outages_today)
        return score

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        outages_today = int((self.coordinator.outages or {}).get("today") or 0)
        _, details = network_health_score(self.coordinator.data, outages_today)
        return details
