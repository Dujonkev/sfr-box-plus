"""Capteurs binaires SFR Box Plus."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SfrBoxConfigEntry
from .api import BoxData, is_cgnat
from .entity import SfrBoxEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SfrBinaryDescription(BinarySensorEntityDescription):
    """Description d'un capteur binaire."""

    value_fn: Callable[[BoxData], bool | None]
    exists_fn: Callable[[BoxData], bool] = lambda _: True


def _up(section: str, key: str) -> Callable[[BoxData], bool | None]:
    def _value(data: BoxData) -> bool | None:
        value = getattr(data, section).get(key)
        return None if value is None else value == "up"

    return _value


BINARY_SENSORS: tuple[SfrBinaryDescription, ...] = (
    SfrBinaryDescription(
        key="internet",
        translation_key="internet",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        value_fn=_up("wan", "status"),
    ),
    SfrBinaryDescription(
        key="ipv6",
        translation_key="ipv6",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        value_fn=_up("wan", "status6"),
        exists_fn=lambda d: "status6" in d.wan,
    ),
    SfrBinaryDescription(
        key="fiber",
        translation_key="fiber",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        value_fn=_up("ftth", "status"),
        exists_fn=lambda d: "status" in d.ftth,
    ),
    SfrBinaryDescription(
        key="paired",
        translation_key="paired",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.authenticated,
    ),
    SfrBinaryDescription(
        key="cgnat",
        translation_key="cgnat",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: is_cgnat(d.wan.get("ip_addr")),
        exists_fn=lambda d: bool(d.wan.get("ip_addr")),
    ),
    SfrBinaryDescription(
        key="voip_in_call",
        translation_key="voip_in_call",
        value_fn=lambda d: d.voip.get("hookstatus") == "offhook",
        exists_fn=lambda d: "hookstatus" in d.voip,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SfrBoxConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée les capteurs binaires."""
    coordinator = entry.runtime_data
    async_add_entities(
        SfrBinarySensor(coordinator, description)
        for description in BINARY_SENSORS
        if description.exists_fn(coordinator.data)
    )


class SfrBinarySensor(SfrBoxEntity, BinarySensorEntity):
    """Capteur binaire de la box."""

    entity_description: SfrBinaryDescription

    @property
    def is_on(self) -> bool | None:
        """État."""
        return self.entity_description.value_fn(self.coordinator.data)
