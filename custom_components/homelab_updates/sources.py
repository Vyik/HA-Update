"""Sources de mises à jour : Proxmox, Portainer (Docker), Nextcloud, Linux apt via SSH."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import aiohttp

from .registry import RegistryClient, repo_key

_LOGGER = logging.getLogger(__name__)
_TIMEOUT = aiohttp.ClientTimeout(total=30)
_MAX_LIST = 60  # nombre max de paquets listés dans les notes


class SourceError(Exception):
    """Erreur de communication avec une source."""


class SourceAuthError(SourceError):
    """Identifiants refusés."""


@dataclass
class UpdateItem:
    """Un élément pouvant être mis à jour (hôte, conteneur, application...)."""

    key: str
    name: str
    installed: str | None
    latest: str | None
    summary: str | None = None
    notes: str | None = None
    url: str | None = None
    attrs: dict[str, Any] = field(default_factory=dict)

    @property
    def has_update(self) -> bool:
        return (
            self.installed is not None
            and self.latest is not None
            and self.installed != self.latest
        )


def _with_pending(base: str, count: int) -> str:
    return base if count == 0 else f"{base} (+{count} MAJ)"


def _package_notes(packages: list[tuple[str, str, str]], title: str) -> str:
    """packages: liste (nom, version installée, nouvelle version)."""
    if not packages:
        return "Tout est à jour."
    lines = [f"### {title} ({len(packages)})", "", "| Paquet | Installé | Disponible |", "|---|---|---|"]
    for name, old, new in packages[:_MAX_LIST]:
        lines.append(f"| {name} | {old} | {new} |")
    if len(packages) > _MAX_LIST:
        lines.append(f"\n… et {len(packages) - _MAX_LIST} autres.")
    return "\n".join(lines)


def _summary(packages: list[tuple[str, str, str]]) -> str | None:
    if not packages:
        return None
    text = ", ".join(p[0] for p in packages)
    return text if len(text) <= 250 else text[:247] + "…"


async def _check(resp: aiohttp.ClientResponse) -> None:
    if resp.status in (401, 403):
        raise SourceAuthError(f"HTTP {resp.status} sur {resp.url.path}")
    if resp.status >= 400:
        raise SourceError(f"HTTP {resp.status} sur {resp.url.path}")


# --------------------------------------------------------------------------- Proxmox


class ProxmoxSource:
    """Paquets apt en attente sur chaque nœud Proxmox (API token)."""

    def __init__(self, session: aiohttp.ClientSession, host: str, port: int,
                 token_id: str, token_secret: str, verify_ssl: bool) -> None:
        self._session = session
        self._host = host
        self._base = f"https://{host}:{port}/api2/json"
        self._headers = {"Authorization": f"PVEAPIToken={token_id}={token_secret}"}
        self._ssl = None if verify_ssl else False
        self.web_url = f"https://{host}:{port}"

    async def _get(self, path: str) -> Any:
        try:
            async with self._session.get(self._base + path, headers=self._headers,
                                         ssl=self._ssl, timeout=_TIMEOUT) as resp:
                await _check(resp)
                return (await resp.json(content_type=None)).get("data")
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SourceError(f"Proxmox injoignable : {err}") from err

    async def fetch(self) -> dict[str, UpdateItem]:
        items: dict[str, UpdateItem] = {}
        for node in await self._get("/nodes") or []:
            name = node["node"]
            if node.get("status") != "online":
                continue
            version = (await self._get(f"/nodes/{name}/version") or {}).get("version", "?")
            installed = f"PVE {version}"
            try:
                raw = await self._get(f"/nodes/{name}/apt/update") or []
            except SourceAuthError:
                items[f"pve_{name}"] = UpdateItem(
                    key=f"pve_{name}", name=f"Proxmox {name}", installed=installed,
                    latest=installed, url=self.web_url,
                    summary="Permission insuffisante pour lister les paquets (voir README).",
                    attrs={"error": "permission", "kind": "proxmox", "node": name,
                           "node_ip": self._host},
                )
                continue

            packages = sorted(
                (p.get("Package", "?"), p.get("OldVersion", "?"), p.get("Version", "?"))
                for p in raw
            )
            pve = next((p for p in packages if p[0] == "pve-manager"), None)
            latest = installed if not packages else _with_pending(
                f"PVE {pve[2]}" if pve else installed, len(packages)
            )
            items[f"pve_{name}"] = UpdateItem(
                key=f"pve_{name}", name=f"Proxmox {name}", installed=installed,
                latest=latest, summary=_summary(packages), url=self.web_url,
                notes=_package_notes(packages, "Paquets à mettre à jour"),
                attrs={"pending_packages": len(packages), "kind": "proxmox", "node": name,
                       "node_ip": self._host},
            )
        return items


# --------------------------------------------------------------------------- Portainer


class PortainerSource:
    """Compare le digest local de chaque conteneur avec celui du registre."""

    def __init__(self, session: aiohttp.ClientSession, registry_session: aiohttp.ClientSession,
                 url: str, api_key: str, verify_ssl: bool) -> None:
        self._session = session
        self._url = url.rstrip("/")
        self._headers = {"X-API-Key": api_key}
        self._ssl = None if verify_ssl else False
        self._registry = RegistryClient(registry_session)
        self._published: dict[str, str | None] = {}

    async def _get(self, path: str, params: dict[str, str] | None = None) -> Any:
        try:
            async with self._session.get(self._url + path, headers=self._headers, params=params,
                                         ssl=self._ssl, timeout=_TIMEOUT) as resp:
                await _check(resp)
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SourceError(f"Portainer injoignable : {err}") from err

    async def fetch(self) -> dict[str, UpdateItem]:
        items: dict[str, UpdateItem] = {}
        remote_cache: dict[str, str | None] = {}
        endpoints = await self._get("/api/endpoints")

        for ep in endpoints:
            ep_id = ep.get("Id")
            if ep.get("Status") != 1:  # 1 = up
                continue
            prefix = f"/api/endpoints/{ep_id}/docker"
            try:
                containers = await self._get(f"{prefix}/containers/json", {"all": "1"})
            except SourceAuthError:
                raise
            except SourceError as err:
                _LOGGER.debug("Environnement %s ignoré : %s", ep.get("Name"), err)
                continue

            node, node_ip = await self._node_identity(prefix, ep)
            for ctn in containers:
                try:
                    item = await self._container_item(prefix, ep, ctn, remote_cache,
                                                      node, node_ip)
                except SourceAuthError:
                    raise
                except Exception as err:  # noqa: BLE001 - un conteneur ne doit pas tout casser
                    _LOGGER.warning("Conteneur %s : vérification impossible (%s)",
                                    ctn.get("Names"), err)
                    continue
                if item:
                    items[item.key] = item
        return items

    async def _node_identity(self, prefix: str, ep: dict) -> tuple[str, str | None]:
        """Nom d'hôte Docker + IP de l'environnement (socket local → hôte de Portainer)."""
        try:
            hostname = (await self._get(f"{prefix}/info")).get("Name")
        except SourceAuthError:
            raise
        except SourceError:
            hostname = None
        url = ep.get("URL") or ""
        ip = urlparse(url).hostname if url.startswith(("tcp://", "http://", "https://")) else None
        return hostname or ep.get("Name") or "Docker", ip or urlparse(self._url).hostname

    async def _container_item(self, prefix: str, ep: dict, ctn: dict,
                              remote_cache: dict[str, str | None],
                              node: str, node_ip: str | None) -> UpdateItem | None:
        name = (ctn.get("Names") or ["?"])[0].lstrip("/")
        details = await self._get(f"{prefix}/containers/{ctn['Id']}/json")
        image_ref = details.get("Config", {}).get("Image") or ctn.get("Image", "")
        if not image_ref or image_ref.startswith("sha256:"):
            return None

        image = await self._get(f"{prefix}/images/{ctn['ImageID']}/json")
        wanted = repo_key(image_ref)
        local_digests = [
            d.split("@", 1)[1]
            for d in image.get("RepoDigests") or []
            if "@" in d and repo_key(d.split("@", 1)[0]) == wanted
        ]
        if not local_digests:
            _LOGGER.debug("Image locale/sans digest ignorée : %s (%s)", name, image_ref)
            return None

        if image_ref not in remote_cache:
            try:
                remote_cache[image_ref] = await self._registry.get_remote_digest(image_ref)
            except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                _LOGGER.warning("Registre injoignable pour %s : %s", image_ref, err)
                remote_cache[image_ref] = None
        remote = remote_cache[image_ref]

        tag = image_ref.rsplit("/", 1)[-1]
        local = local_digests[0]
        installed = f"{tag} · {local[7:19]}"
        if remote is None or remote in local_digests:
            latest = installed
        else:
            latest = f"{tag} · {remote[7:19]}"

        published = None
        if latest != installed:
            cache_key = f"{image_ref}@{remote}"
            if cache_key not in self._published:
                self._published[cache_key] = await self._registry.get_published(image_ref)
            published = self._published[cache_key]

        net = details.get("NetworkSettings") or {}
        mode = (details.get("HostConfig") or {}).get("NetworkMode", "")
        ips = [n.get("IPAddress") for n in (net.get("Networks") or {}).values() if n.get("IPAddress")]
        ip = node_ip if mode == "host" else (", ".join(ips) or None)
        ports = sorted({
            f"{p['PublicPort']}→{p['PrivatePort']}"
            for p in ctn.get("Ports") or [] if p.get("PublicPort")
        })

        labels = details.get("Config", {}).get("Labels") or {}
        stack = labels.get("com.docker.compose.project")
        version_label = labels.get("org.opencontainers.image.version")
        key = f"docker_{ep.get('Id')}_{name}"
        return UpdateItem(
            key=key,
            name=name,
            installed=installed,
            latest=latest,
            summary=(f"Nouvelle image disponible pour {image_ref}" if latest != installed else None),
            notes=(
                f"**Image :** `{image_ref}`\n\n"
                f"**Digest local :** `{local}`\n\n"
                f"**Digest registre :** `{remote or 'inconnu'}`\n\n"
                + (f"**Stack :** {stack}\n\n" if stack else "")
                + "Mettre à jour : *Pull and redeploy* de la stack dans Portainer "
                  "(ou *Recreate* avec *Re-pull image*)."
            ),
            attrs={
                "image": image_ref,
                "environment": ep.get("Name"),
                "stack": stack,
                "image_version": version_label,
                "container_state": ctn.get("State"),
                "remote_digest": remote,
                "kind": "docker",
                "node": node,
                "node_ip": node_ip,
                "ip": ip,
                "ports": ", ".join(ports) or None,
                "published": published,
            },
        )


# --------------------------------------------------------------------------- Nextcloud


class NextcloudSource:
    """Version de Nextcloud + mises à jour d'apps via l'API serverinfo."""

    def __init__(self, session: aiohttp.ClientSession, url: str, username: str,
                 password: str, verify_ssl: bool) -> None:
        self._session = session
        self._url = url.rstrip("/")
        self._auth = aiohttp.BasicAuth(username, password)
        self._ssl = None if verify_ssl else False

    async def fetch(self) -> dict[str, UpdateItem]:
        endpoint = f"{self._url}/ocs/v2.php/apps/serverinfo/api/v1/info"
        params = {"format": "json", "skipApps": "false", "skipUpdate": "false"}
        headers = {"OCS-APIRequest": "true", "Accept": "application/json"}
        try:
            async with self._session.get(endpoint, params=params, headers=headers, auth=self._auth,
                                         ssl=self._ssl, timeout=_TIMEOUT) as resp:
                await _check(resp)
                payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SourceError(f"Nextcloud injoignable : {err}") from err

        try:
            data = payload["ocs"]["data"]
            system = data["nextcloud"]["system"]
        except (KeyError, TypeError) as err:
            raise SourceError("Réponse serverinfo inattendue (compte admin requis)") from err

        version = system.get("version", "?")
        update = system.get("update") or {}
        latest = version
        if update.get("available") and update.get("available_version"):
            latest = str(update["available_version"])

        host = urlparse(self._url).hostname
        nc_attrs = {"kind": "nextcloud", "node": "Nextcloud", "node_ip": host}
        items = {
            "nextcloud": UpdateItem(
                key="nextcloud", name="Nextcloud", installed=version, latest=latest,
                url=f"{self._url}/settings/admin/overview",
                summary=(f"Nextcloud {latest} disponible" if latest != version else None),
                attrs=dict(nc_attrs),
            )
        }

        apps = system.get("apps") or data["nextcloud"].get("apps") or {}
        app_updates = apps.get("app_updates") or {}
        if isinstance(app_updates, list):  # PHP sérialise un tableau vide en []
            app_updates = {}
        packages = sorted((app, "", str(ver)) for app, ver in app_updates.items())
        base = f"{apps.get('num_installed', '?')} apps"
        items["nextcloud_apps"] = UpdateItem(
            key="nextcloud_apps", name="Applications Nextcloud", installed=base,
            latest=_with_pending(base, len(packages)),
            url=f"{self._url}/settings/apps/updates",
            summary=_summary(packages),
            notes=_package_notes(packages, "Applications à mettre à jour"),
            attrs={"pending_apps": len(packages), **nc_attrs},
        )
        return items


# --------------------------------------------------------------------------- SSH / apt

_APT_LINE = re.compile(r"^(?P<pkg>[^/\s]+)/(?P<suite>\S+)\s+(?P<new>\S+)\s+\S+\s+\[upgradable from: (?P<old>[^\]]+)\]")
_OS_PRETTY = re.compile(r'^PRETTY_NAME="?([^"\n]*)"?', re.M)


def parse_apt_upgradable(output: str) -> list[tuple[str, str, str, str]]:
    """Retourne (paquet, ancienne, nouvelle, suite)."""
    result = []
    for line in output.splitlines():
        if m := _APT_LINE.match(line.strip()):
            result.append((m["pkg"], m["old"], m["new"], m["suite"]))
    return sorted(result)


class SshAptSource:
    """Exécute `apt list --upgradable` sur une machine Debian/Ubuntu."""

    def __init__(self, host: str, port: int, username: str,
                 password: str | None, private_key: str | None) -> None:
        self._host = host
        self._port = port
        self._username = username
        self._password = password or None
        self._private_key = (private_key or "").strip() or None

    async def fetch(self) -> dict[str, UpdateItem]:
        import asyncssh  # import tardif : dépendance lourde

        kwargs: dict[str, Any] = {
            "port": self._port,
            "username": self._username,
            "known_hosts": None,
            "connect_timeout": 20,
        }
        if self._private_key:
            try:
                kwargs["client_keys"] = [asyncssh.import_private_key(self._private_key, self._password)]
            except (asyncssh.KeyImportError, ValueError) as err:
                raise SourceAuthError(f"Clé privée invalide : {err}") from err
        else:
            kwargs["client_keys"] = []
            kwargs["password"] = self._password

        try:
            async with asyncssh.connect(self._host, **kwargs) as conn:
                os_release = (await conn.run("cat /etc/os-release", check=False)).stdout or ""
                apt = await conn.run("LANG=C apt list --upgradable 2>/dev/null", check=False)
                reboot = await conn.run(
                    "test -f /var/run/reboot-required && echo yes || echo no", check=False)
                kernel = (await conn.run("uname -r", check=False)).stdout or ""
                hostname = ((await conn.run("hostname", check=False)).stdout or "").strip()
        except asyncssh.PermissionDenied as err:
            raise SourceAuthError(f"SSH refusé : {err}") from err
        except (OSError, asyncssh.Error, asyncio.TimeoutError) as err:
            raise SourceError(f"SSH injoignable : {err}") from err

        if apt.exit_status not in (0, None):
            raise SourceError("`apt` introuvable : seules les distributions Debian/Ubuntu sont gérées")

        m = _OS_PRETTY.search(os_release)
        os_name = m.group(1) if m else "Linux"
        upgrades = parse_apt_upgradable(apt.stdout or "")
        packages = [(p, old, new) for p, old, new, _ in upgrades]
        security = sum(1 for *_, suite in upgrades if "security" in suite)
        reboot_required = (reboot.stdout or "").strip() == "yes"

        key = f"apt_{self._host}"
        return {
            key: UpdateItem(
                key=key, name=f"Système ({os_name})", installed=os_name,
                latest=_with_pending(os_name, len(packages)),
                summary=_summary(packages),
                notes=_package_notes(packages, "Paquets à mettre à jour")
                + ("\n\n⚠️ **Redémarrage requis.**" if reboot_required else ""),
                attrs={
                    "pending_packages": len(packages),
                    "security_updates": security,
                    "reboot_required": reboot_required,
                    "kernel": kernel.strip(),
                    "kind": "apt",
                    "node": hostname or self._host,
                    "node_ip": self._host,
                },
            )
        }
