"""Client minimal pour l'API Docker Registry v2 (lecture du digest distant d'une image)."""

from __future__ import annotations

import hashlib
import logging
import re

import aiohttp

_LOGGER = logging.getLogger(__name__)

_MANIFEST_ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.docker.distribution.manifest.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
    ]
)
_TIMEOUT = aiohttp.ClientTimeout(total=30)
_CHALLENGE_RE = re.compile(r'(\w+)="([^"]*)"')

_DOCKER_HUB_ALIASES = ("docker.io", "index.docker.io", "registry-1.docker.io")


class ImageRef:
    """Référence d'image décomposée : registre, dépôt, tag."""

    def __init__(self, registry: str, repository: str, tag: str, pinned: bool) -> None:
        self.registry = registry
        self.repository = repository
        self.tag = tag
        self.pinned = pinned  # référence figée par digest (image@sha256:...)

    def __repr__(self) -> str:
        return f"ImageRef({self.registry}/{self.repository}:{self.tag})"


def parse_image_ref(ref: str) -> ImageRef:
    """Décompose 'mysql:9.7', 'ghcr.io/org/app:1', 'stalwartlabs/stalwart:v1'..."""
    pinned = False
    if "@" in ref:
        ref = ref.split("@", 1)[0]
        pinned = True

    first, sep, rest = ref.partition("/")
    if sep and ("." in first or ":" in first or first == "localhost"):
        registry, path = first, rest
    else:
        registry, path = "docker.io", ref

    last = path.rsplit("/", 1)[-1]
    if ":" in last:
        path, tag = path.rsplit(":", 1)
    else:
        tag = "latest"

    if registry in _DOCKER_HUB_ALIASES:
        registry = "registry-1.docker.io"
        if "/" not in path:
            path = f"library/{path}"

    return ImageRef(registry, path, tag, pinned)


def repo_key(ref: str) -> str:
    """Clé normalisée 'registre/dépôt' (sans tag) pour comparer des RepoDigests."""
    parsed = parse_image_ref(ref)
    return f"{parsed.registry}/{parsed.repository}"


class RegistryClient:
    """Interroge les registres (Docker Hub, ghcr.io, lscr.io, quay.io...) en anonyme."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session
        self._tokens: dict[str, str] = {}

    async def get_remote_digest(self, ref: str) -> str | None:
        """Retourne le digest distant du tag, ou None si non déterminable."""
        image = parse_image_ref(ref)
        if image.pinned:
            return None
        url = f"https://{image.registry}/v2/{image.repository}/manifests/{image.tag}"
        cache_key = f"{image.registry}/{image.repository}"

        for attempt in range(2):
            headers = {"Accept": _MANIFEST_ACCEPT}
            if token := self._tokens.get(cache_key):
                headers["Authorization"] = f"Bearer {token}"

            async with self._session.head(url, headers=headers, timeout=_TIMEOUT) as resp:
                if resp.status == 401 and attempt == 0:
                    challenge = resp.headers.get("WWW-Authenticate", "")
                    token = await self._fetch_token(challenge, image.repository)
                    if token is None:
                        return None
                    self._tokens[cache_key] = token
                    continue
                if resp.status == 404:
                    _LOGGER.debug("Tag introuvable sur le registre : %s", image)
                    return None
                resp.raise_for_status()
                if digest := resp.headers.get("Docker-Content-Digest"):
                    return digest

            # Certains registres ne renvoient pas le digest sur HEAD : on le calcule.
            async with self._session.get(url, headers=headers, timeout=_TIMEOUT) as resp:
                resp.raise_for_status()
                if digest := resp.headers.get("Docker-Content-Digest"):
                    return digest
                body = await resp.read()
                return "sha256:" + hashlib.sha256(body).hexdigest()
        return None

    async def _fetch_token(self, challenge: str, repository: str) -> str | None:
        if not challenge.lower().startswith("bearer"):
            _LOGGER.debug("Authentification registre non supportée : %s", challenge)
            return None
        params = dict(_CHALLENGE_RE.findall(challenge))
        realm = params.pop("realm", None)
        if not realm:
            return None
        params.setdefault("scope", f"repository:{repository}:pull")
        async with self._session.get(realm, params=params, timeout=_TIMEOUT) as resp:
            resp.raise_for_status()
            data = await resp.json(content_type=None)
        return data.get("token") or data.get("access_token")

    async def get_published(self, ref: str) -> str | None:
        """Date de publication du tag (Docker Hub uniquement), format ISO."""
        image = parse_image_ref(ref)
        if image.pinned or image.registry != "registry-1.docker.io":
            return None
        url = f"https://hub.docker.com/v2/repositories/{image.repository}/tags/{image.tag}"
        try:
            async with self._session.get(url, timeout=_TIMEOUT) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("Date de publication indisponible pour %s : %s", ref, err)
            return None
        return data.get("tag_last_pushed") or data.get("last_updated")
