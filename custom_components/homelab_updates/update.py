"""Entités `update` : une par hôte / conteneur / application."""

from __future__ import annotations

from typing import Any

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import SOURCE_ICONS
from .coordinator import HomelabCoordinator
from .entity import HomelabEntity
from .sources import UpdateItem


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: HomelabCoordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def _add_new() -> None:
        new_keys = [k for k in (coordinator.data or {}) if k not in known]
        if not new_keys:
            return
        known.update(new_keys)
        async_add_entities(HomelabUpdateEntity(coordinator, k) for k in new_keys)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class HomelabUpdateEntity(HomelabEntity, UpdateEntity):
    """Mise à jour en lecture seule (aucune installation déclenchée depuis HA)."""

    _attr_supported_features = UpdateEntityFeature.RELEASE_NOTES
    _attr_entity_picture = None

    def __init__(self, coordinator: HomelabCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        item = coordinator.data[key]
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{key}"
        self._attr_name = item.name
        self._attr_title = item.name
        self._attr_icon = SOURCE_ICONS.get(coordinator.source_type)

    @property
    def _item(self) -> UpdateItem | None:
        return (self.coordinator.data or {}).get(self._key)

    @property
    def available(self) -> bool:
        return super().available and self._item is not None

    @property
    def installed_version(self) -> str | None:
        return self._item.installed if self._item else None

    @property
    def latest_version(self) -> str | None:
        return self._item.latest if self._item else None

    @property
    def release_summary(self) -> str | None:
        return self._item.summary if self._item else None

    @property
    def release_url(self) -> str | None:
        return self._item.url if self._item else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self._item.attrs if self._item else None

    def version_is_newer(self, latest_version: str, installed_version: str) -> bool:
        # Nos « versions » sont parfois des libellés (digests, nombre de paquets).
        return latest_version != installed_version

    async def async_release_notes(self) -> str | None:
        return self._item.notes if self._item else None
