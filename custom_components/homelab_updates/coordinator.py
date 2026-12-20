"""Coordinateur de rafraîchissement + fabrique de sources."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_URL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_API_KEY,
    CONF_PRIVATE_KEY,
    CONF_SCAN_INTERVAL,
    CONF_SOURCE_TYPE,
    CONF_TOKEN_ID,
    CONF_TOKEN_SECRET,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    SOURCE_NEXTCLOUD,
    SOURCE_PORTAINER,
    SOURCE_PROXMOX,
    SOURCE_SSH,
)
from .sources import (
    NextcloudSource,
    PortainerSource,
    ProxmoxSource,
    SourceError,
    SshAptSource,
    UpdateItem,
)

_LOGGER = logging.getLogger(__name__)


def create_source(hass: HomeAssistant, data: dict[str, Any]):
    """Instancie la source correspondant aux données de configuration."""
    kind = data[CONF_SOURCE_TYPE]
    verify = data.get(CONF_VERIFY_SSL, True)
    session = async_get_clientsession(hass, verify_ssl=verify)

    if kind == SOURCE_PROXMOX:
        return ProxmoxSource(session, data[CONF_HOST], data.get(CONF_PORT, 8006),
                             data[CONF_TOKEN_ID], data[CONF_TOKEN_SECRET], verify)
    if kind == SOURCE_PORTAINER:
        return PortainerSource(session, async_get_clientsession(hass), data[CONF_URL],
                               data[CONF_API_KEY], verify)
    if kind == SOURCE_NEXTCLOUD:
        return NextcloudSource(session, data[CONF_URL], data[CONF_USERNAME],
                               data[CONF_PASSWORD], verify)
    if kind == SOURCE_SSH:
        return SshAptSource(data[CONF_HOST], data.get(CONF_PORT, 22), data[CONF_USERNAME],
                            data.get(CONF_PASSWORD), data.get(CONF_PRIVATE_KEY))
    raise ValueError(f"Type de source inconnu : {kind}")


class HomelabCoordinator(DataUpdateCoordinator[dict[str, UpdateItem]]):
    """Récupère périodiquement les mises à jour d'une source."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        minutes = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(minutes=minutes),
        )
        self.source_type: str = entry.data[CONF_SOURCE_TYPE]
        self.source = create_source(hass, dict(entry.data))

    async def _async_update_data(self) -> dict[str, UpdateItem]:
        try:
            return await self.source.fetch()
        except SourceError as err:
            raise UpdateFailed(str(err)) from err
