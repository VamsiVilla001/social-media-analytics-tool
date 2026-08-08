"""Connector registry — the single place platforms are wired in.

Adding Twitch/X/Discord means implementing the contract and adding one entry here.
"""

from __future__ import annotations

from typing import Any

from app.connectors.base.connector import SocialConnector
from app.connectors.base.errors import ConnectorError, NotSupportedError
from app.connectors.base.types import SourceContext
from app.connectors.instagram.connector import (
    InstagramCommentsConnector,
    InstagramLiveCommentsConnector,
)
from app.connectors.youtube.connector import (
    YouTubeCommentsConnector,
    YouTubeLiveChatConnector,
)
from app.core.enums import Platform, SourceType

_REGISTRY: dict[tuple[Platform, SourceType], type[SocialConnector]] = {
    (Platform.YOUTUBE, SourceType.LIVE_CHAT): YouTubeLiveChatConnector,
    (Platform.YOUTUBE, SourceType.LIVE): YouTubeLiveChatConnector,
    (Platform.YOUTUBE, SourceType.COMMENTS): YouTubeCommentsConnector,
    (Platform.YOUTUBE, SourceType.POST): YouTubeCommentsConnector,
    (Platform.INSTAGRAM, SourceType.COMMENTS): InstagramCommentsConnector,
    (Platform.INSTAGRAM, SourceType.POST): InstagramCommentsConnector,
    (Platform.INSTAGRAM, SourceType.REEL): InstagramCommentsConnector,
    (Platform.INSTAGRAM, SourceType.LIVE): InstagramLiveCommentsConnector,
}


def supported_source_types(platform: Platform) -> list[SourceType]:
    return sorted({key[1] for key in _REGISTRY if key[0] == platform}, key=lambda t: t.value)


def is_supported(platform: Platform, source_type: SourceType) -> bool:
    return (platform, source_type) in _REGISTRY


def get_connector_class(
    platform: Platform, source_type: SourceType
) -> type[SocialConnector]:
    try:
        return _REGISTRY[(platform, source_type)]
    except KeyError as exc:
        raise NotSupportedError(
            f"{platform.value} does not support {source_type.value} collection yet"
        ) from exc


def build_connector(context: SourceContext) -> SocialConnector:
    connector_cls = get_connector_class(context.platform, context.source_type)
    return connector_cls(context)


async def verify_credential(
    platform: Platform, secret: str, configuration: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Used by the Connections screen. Returns a small, secret-free result."""
    configuration = configuration or {}
    if platform == Platform.YOUTUBE:
        from app.connectors.youtube.client import YouTubeClient

        client = YouTubeClient(secret)
        try:
            return await client.verify()
        finally:
            await client.aclose()

    if platform == Platform.INSTAGRAM:
        from app.connectors.instagram.client import InstagramClient

        client = InstagramClient(secret, version=configuration.get("graph_version"))
        try:
            return await client.verify()
        finally:
            await client.aclose()

    raise NotSupportedError(f"{platform.value} connections are not implemented yet")


__all__ = [
    "ConnectorError",
    "build_connector",
    "get_connector_class",
    "is_supported",
    "supported_source_types",
    "verify_credential",
]
