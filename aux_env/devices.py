"""
DeviceProfile registry — the single source of truth for the device classes the
suite renders and tests against.

Everything that opens a browser (the scraper, the stealth CAPTCHA guard, the
UX scanner's multi-viewport screenshots, and the Mode-2 browser runner) should
resolve its viewport / user-agent from here rather than hard-coding pixel sizes,
so "desktop", "tablet" and "phone" mean exactly one thing across the codebase.

Two testing surfaces consume these:
  * web testing    → the ``desktop`` profile (and, secondarily, ``tablet``)
  * mobile testing → the ``phone`` profile (and, secondarily, ``tablet``)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

# User-agent strings kept in one place so stealth/browser code stays consistent.
_UA_DESKTOP = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)
_UA_PHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/17.0 Mobile/15E148 Safari/604.1"
)
_UA_TABLET = (
    "Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/17.0 Mobile/15E148 Safari/604.1"
)


@dataclass(frozen=True)
class DeviceProfile:
    """A single, canonical rendering target."""

    key: str                 # registry key: "desktop" | "tablet" | "phone"
    label: str               # human-readable label
    category: str            # "web" | "mobile" — which testing surface owns it
    width: int
    height: int
    device_scale_factor: float
    is_mobile: bool
    has_touch: bool
    user_agent: str

    @property
    def viewport(self) -> Dict[str, int]:
        """Playwright-style viewport dict."""
        return {"width": self.width, "height": self.height}

    def context_kwargs(self) -> Dict[str, object]:
        """Keyword args for ``browser.new_context`` / ``new_page``."""
        return {
            "viewport": self.viewport,
            "user_agent": self.user_agent,
            "device_scale_factor": self.device_scale_factor,
            "is_mobile": self.is_mobile,
            "has_touch": self.has_touch,
        }


# ── The registry ────────────────────────────────────────────────────────────────
# Viewport sizes match what the UX scanner has always used so screenshots are
# unchanged; the registry simply makes them the single source of truth.

DEVICE_PROFILES: Dict[str, DeviceProfile] = {
    "desktop": DeviceProfile(
        key="desktop", label="Desktop", category="web",
        width=1440, height=900, device_scale_factor=1.0,
        is_mobile=False, has_touch=False, user_agent=_UA_DESKTOP,
    ),
    "tablet": DeviceProfile(
        key="tablet", label="Tablet", category="mobile",
        width=768, height=1024, device_scale_factor=2.0,
        is_mobile=True, has_touch=True, user_agent=_UA_TABLET,
    ),
    "phone": DeviceProfile(
        key="phone", label="Phone", category="mobile",
        width=390, height=844, device_scale_factor=3.0,
        is_mobile=True, has_touch=True, user_agent=_UA_PHONE,
    ),
}

#: Default per testing surface.
DEFAULT_WEB_DEVICE = "desktop"
DEFAULT_MOBILE_DEVICE = "phone"

#: Backwards-compatible viewport map (``{"desktop": {"width":..,"height":..}}``)
#: consumed by the UX scanner. Derived from the registry so it can never drift.
VIEWPORTS: Dict[str, Dict[str, int]] = {
    k: p.viewport for k, p in DEVICE_PROFILES.items()
}


def get_device(key: str) -> DeviceProfile:
    """Look up a profile by key (``desktop`` / ``tablet`` / ``phone``)."""
    try:
        return DEVICE_PROFILES[key]
    except KeyError as exc:
        raise KeyError(
            f"Unknown device profile {key!r}; "
            f"known: {', '.join(DEVICE_PROFILES)}"
        ) from exc


def devices_for_category(category: str) -> List[DeviceProfile]:
    """All profiles belonging to a testing surface (``web`` or ``mobile``)."""
    return [p for p in DEVICE_PROFILES.values() if p.category == category]
