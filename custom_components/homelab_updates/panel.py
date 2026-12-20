"""Enregistre automatiquement le tableau de bord « Mises à jour » dans la barre latérale."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components import frontend
from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

URL_PATH = "homelab-updates"
DASHBOARD_FILE = str(Path(__file__).parent / "dashboard.yaml")


def _dashboards(hass: HomeAssistant) -> dict:
    try:
        from homeassistant.components.lovelace.const import LOVELACE_DATA

        return hass.data[LOVELACE_DATA].dashboards
    except (ImportError, KeyError, AttributeError):
        return hass.data["lovelace"]["dashboards"]  # anciennes versions


def async_register_dashboard(hass: HomeAssistant) -> None:
    """Ajoute le tableau de bord (lecture seule, fourni par l'intégration)."""
    try:
        from homeassistant.components.lovelace.dashboard import LovelaceYAML

        dashboards = _dashboards(hass)
        config = {
            "mode": "yaml",
            "filename": DASHBOARD_FILE,
            "title": "Mises à jour",
            "icon": "mdi:update",
            "show_in_sidebar": True,
            "require_admin": False,
        }
        dashboards[URL_PATH] = LovelaceYAML(hass, URL_PATH, config)
        frontend.async_register_built_in_panel(
            hass,
            "lovelace",
            sidebar_title="Mises à jour",
            sidebar_icon="mdi:update",
            frontend_url_path=URL_PATH,
            config={"mode": "yaml"},
            require_admin=False,
            update=True,
        )
    except Exception:  # noqa: BLE001 - API interne de Lovelace : ne jamais bloquer l'intégration
        _LOGGER.warning(
            "Impossible de créer le tableau de bord automatiquement ; "
            "utilisez dashboard/mises-a-jour.yaml du dépôt", exc_info=True
        )


def async_unregister_dashboard(hass: HomeAssistant) -> None:
    try:
        frontend.async_remove_panel(hass, URL_PATH)
        _dashboards(hass).pop(URL_PATH, None)
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Suppression du tableau de bord ignorée", exc_info=True)
