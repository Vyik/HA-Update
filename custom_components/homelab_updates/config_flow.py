"""Assistant de configuration : un menu, puis un formulaire par type de source."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_URL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_API_KEY,
    CONF_PRIVATE_KEY,
    CONF_SCAN_INTERVAL,
    CONF_SOURCE_TYPE,
    CONF_TOKEN_ID,
    CONF_TOKEN_SECRET,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MIN_SCAN_INTERVAL,
    SOURCE_LABELS,
    SOURCE_NEXTCLOUD,
    SOURCE_PORTAINER,
    SOURCE_PROXMOX,
    SOURCE_SSH,
    SOURCE_TYPES,
)
from .coordinator import create_source
from .sources import SourceAuthError, SourceError

_LOGGER = logging.getLogger(__name__)

_PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
_URL = TextSelector(TextSelectorConfig(type=TextSelectorType.URL))
_PORT = NumberSelector(NumberSelectorConfig(min=1, max=65535, mode=NumberSelectorMode.BOX))

SCHEMAS = {
    SOURCE_PROXMOX: vol.Schema({
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_PORT, default=8006): _PORT,
        vol.Required(CONF_TOKEN_ID): str,
        vol.Required(CONF_TOKEN_SECRET): _PASSWORD,
        vol.Required(CONF_VERIFY_SSL, default=False): bool,
    }),
    SOURCE_PORTAINER: vol.Schema({
        vol.Required(CONF_URL): _URL,
        vol.Required(CONF_API_KEY): _PASSWORD,
        vol.Required(CONF_VERIFY_SSL, default=False): bool,
    }),
    SOURCE_NEXTCLOUD: vol.Schema({
        vol.Required(CONF_URL): _URL,
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): _PASSWORD,
        vol.Required(CONF_VERIFY_SSL, default=True): bool,
    }),
    SOURCE_SSH: vol.Schema({
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_PORT, default=22): _PORT,
        vol.Required(CONF_USERNAME): str,
        vol.Optional(CONF_PASSWORD): _PASSWORD,
        vol.Optional(CONF_PRIVATE_KEY): TextSelector(TextSelectorConfig(multiline=True)),
    }),
}


def _normalize_host(data: dict[str, Any]) -> None:
    """Accepte « 192.168.1.10 », « https://192.168.1.10:8006/ », « pve.lan:8006 »…"""
    raw = str(data[CONF_HOST]).strip()
    parsed = urlparse(raw if "://" in raw else f"//{raw}")
    if parsed.hostname:
        data[CONF_HOST] = parsed.hostname
        if parsed.port:
            data[CONF_PORT] = parsed.port


def _identity(kind: str, data: dict[str, Any]) -> str:
    if CONF_URL in data:
        return urlparse(data[CONF_URL]).netloc or data[CONF_URL]
    return data[CONF_HOST]


class HomelabUpdatesConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=SOURCE_TYPES)

    async def _source_step(self, kind: str, user_input: dict[str, Any] | None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**user_input, CONF_SOURCE_TYPE: kind}
            if CONF_PORT in data:
                data[CONF_PORT] = int(data[CONF_PORT])
            if CONF_HOST in data:
                _normalize_host(data)
            if CONF_URL in data:
                data[CONF_URL] = data[CONF_URL].rstrip("/")
            ident = _identity(kind, data)
            await self.async_set_unique_id(f"{kind}_{ident}".lower())
            self._abort_if_unique_id_configured()

            if kind == SOURCE_SSH and not (data.get(CONF_PASSWORD) or data.get(CONF_PRIVATE_KEY)):
                errors["base"] = "missing_credentials"
            else:
                try:
                    await create_source(self.hass, data).fetch()
                except SourceAuthError:
                    errors["base"] = "invalid_auth"
                except SourceError as err:
                    _LOGGER.warning("Test de connexion échoué : %s", err)
                    errors["base"] = "cannot_connect"
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Erreur inattendue")
                    errors["base"] = "unknown"
                else:
                    return self.async_create_entry(
                        title=f"{SOURCE_LABELS[kind]} – {ident}", data=data
                    )

        return self.async_show_form(
            step_id=kind,
            data_schema=self.add_suggested_values_to_schema(SCHEMAS[kind], user_input or {}),
            errors=errors,
        )

    async def async_step_proxmox(self, user_input=None) -> ConfigFlowResult:
        return await self._source_step(SOURCE_PROXMOX, user_input)

    async def async_step_portainer(self, user_input=None) -> ConfigFlowResult:
        return await self._source_step(SOURCE_PORTAINER, user_input)

    async def async_step_nextcloud(self, user_input=None) -> ConfigFlowResult:
        return await self._source_step(SOURCE_NEXTCLOUD, user_input)

    async def async_step_ssh(self, user_input=None) -> ConfigFlowResult:
        return await self._source_step(SOURCE_SSH, user_input)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return HomelabOptionsFlow()


class HomelabOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                data={CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL])}
            )
        current = self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required(CONF_SCAN_INTERVAL, default=current): NumberSelector(
                    NumberSelectorConfig(min=MIN_SCAN_INTERVAL, max=1440, step=5,
                                         unit_of_measurement="min",
                                         mode=NumberSelectorMode.BOX)
                ),
            }),
        )
