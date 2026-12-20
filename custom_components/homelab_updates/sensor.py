"""Capteur : nombre de mises à jour en attente par source."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import HomelabCoordinator
from .entity import HomelabEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([PendingUpdatesSensor(entry.runtime_data)])


class PendingUpdatesSensor(HomelabEntity, SensorEntity):
    _attr_translation_key = "pending_updates"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:package-up"

    def __init__(self, coordinator: HomelabCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_pending"

    @property
    def native_value(self) -> int:
        return sum(1 for i in (self.coordinator.data or {}).values() if i.has_update)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        items = (self.coordinator.data or {}).values()
        return {
            "updates": [
                {"name": i.name, "installed": i.installed, "latest": i.latest}
                for i in items
                if i.has_update
            ],
            "checked_items": len(self.coordinator.data or {}),
        }
