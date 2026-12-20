"""Constantes de l'intégration Homelab Updates."""

DOMAIN = "homelab_updates"

CONF_SOURCE_TYPE = "source_type"
CONF_TOKEN_ID = "token_id"
CONF_TOKEN_SECRET = "token_secret"
CONF_API_KEY = "api_key"
CONF_PRIVATE_KEY = "private_key"
CONF_SCAN_INTERVAL = "scan_interval"

SOURCE_PROXMOX = "proxmox"
SOURCE_PORTAINER = "portainer"
SOURCE_NEXTCLOUD = "nextcloud"
SOURCE_SSH = "ssh"

SOURCE_TYPES = [SOURCE_PROXMOX, SOURCE_PORTAINER, SOURCE_NEXTCLOUD, SOURCE_SSH]

SOURCE_LABELS = {
    SOURCE_PROXMOX: "Proxmox VE",
    SOURCE_PORTAINER: "Docker (Portainer)",
    SOURCE_NEXTCLOUD: "Nextcloud",
    SOURCE_SSH: "Linux (apt via SSH)",
}

SOURCE_ICONS = {
    SOURCE_PROXMOX: "mdi:server",
    SOURCE_PORTAINER: "mdi:docker",
    SOURCE_NEXTCLOUD: "mdi:cloud",
    SOURCE_SSH: "mdi:linux",
}

# minutes
DEFAULT_SCAN_INTERVAL = 60
MIN_SCAN_INTERVAL = 5

SERVICE_REFRESH = "refresh"
