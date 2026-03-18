from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import requests


ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"


class RouteError(RuntimeError):
    pass


def _parse_duration_to_min(duration_str: str) -> int:
    # duration is like "1234s"
    if not duration_str or not duration_str.endswith("s"):
        raise RouteError(f"Unexpected duration format: {duration_str!r}")
    sec = int(duration_str[:-1])
    return max(1, (sec + 59) // 60)


def load_env_from_system_dir() -> None:
    """Load key-value pairs from `system/.env` into process env.

    - Does not override existing environment variables.
    - Minimal implementation to avoid adding extra dependencies.
    """

    env_path = Path(__file__).with_name(".env")
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def get_api_key() -> Optional[str]:
    load_env_from_system_dir()
    api_key = os.environ.get("GOOGLE_MAPS_API_KEY")
    return api_key.strip() if api_key else None


def get_duration_min(origin_address: str, destination_address: str, timeout_sec: int = 15) -> int:
    """Fetch drive duration (minutes) by Google Routes API.

    Prototype assumptions:
    - uses address strings directly (no Place ID)
    - traffic unaware
    """

    api_key = get_api_key()
    if not api_key:
        raise RouteError("GOOGLE_MAPS_API_KEY is not set (system/.env or env var)")

    body = {
        "origin": {"address": origin_address},
        "destination": {"address": destination_address},
        "travelMode": "DRIVE",
        "routingPreference": "TRAFFIC_UNAWARE",
        "languageCode": "ja-JP",
        "units": "METRIC",
    }

    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": "routes.duration",
    }

    resp = requests.post(ROUTES_URL, json=body, headers=headers, timeout=timeout_sec)
    if resp.status_code != 200:
        reason = None
        status = None
        try:
            payload = resp.json()
            err = payload.get("error") or {}
            status = err.get("status")
            details = err.get("details") or []
            for d in details:
                if isinstance(d, dict) and d.get("reason"):
                    reason = d.get("reason")
                    break
        except Exception:
            pass

        parts = ["Routes API error", str(resp.status_code)]
        if status:
            parts.append(str(status))
        if reason:
            parts.append(str(reason))
        raise RouteError(" ".join(parts))

    data = resp.json()
    routes = data.get("routes") or []
    if not routes:
        raise RouteError(f"No route found: {origin_address} -> {destination_address}")

    duration = routes[0].get("duration")
    return _parse_duration_to_min(duration)
