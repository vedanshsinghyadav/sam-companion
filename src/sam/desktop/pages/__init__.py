"""The pages of the window, in the order of the list on the left."""

from __future__ import annotations

from sam.desktop.pages.base import Page
from sam.desktop.pages.chat import ChatPage
from sam.desktop.pages.home import HomePage
from sam.desktop.pages.private import MemoryPage, PermissionsPage
from sam.desktop.pages.settings import (
    AvatarPage,
    FeaturesPage,
    ModelsPage,
    PersonalityPage,
    VoicePage,
)
from sam.desktop.pages.system import SystemPage

PAGES: dict[str, type[Page]] = {
    "home": HomePage,
    "chat": ChatPage,
    "personality": PersonalityPage,
    "voice": VoicePage,
    "avatar": AvatarPage,
    "models": ModelsPage,
    "features": FeaturesPage,
    "memory": MemoryPage,
    "permissions": PermissionsPage,
    "system": SystemPage,
}

__all__ = ["PAGES", "Page"]
