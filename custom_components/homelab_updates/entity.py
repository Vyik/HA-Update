"""Base commune des entités."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, SOURCE_LABELS
from .coordinator import HomelabCoordinator


class HomelabEntity(CoordinatorEntity[HomelabCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: HomelabCoordinator) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Homelab Updates",
            model=SOURCE_LABELS.get(coordinator.source_type, coordinator.source_type),
        )
