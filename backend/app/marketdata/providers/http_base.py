from __future__ import annotations

import httpx

from ..base import AuthError, MarketDataProvider, ProviderError, RateLimited, SymbolNotFound


class HttpProvider(MarketDataProvider):
    base_url = ""
    timeout = 15.0

    def __init__(self, api_key: str | None = None, client: httpx.Client | None = None, **opts):
        self.api_key = api_key
        self.opts = opts
        self.client = client or httpx.Client(timeout=self.timeout, follow_redirects=True)

    def headers(self) -> dict:
        return {"Accept": "application/json"}

    def get(self, path: str, params: dict | None = None, url: str | None = None):
        if self.requires_key and not self.api_key:
            raise AuthError(f"{self.name}: no API key configured (Settings > Data providers)")
        try:
            r = self.client.get(url or (self.base_url + path), params=params, headers=self.headers())
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.name}: network error: {e}") from e
        if r.status_code in (401, 403):
            raise AuthError(f"{self.name}: HTTP {r.status_code} - key invalid or plan does not include this data")
        if r.status_code == 404:
            raise SymbolNotFound(f"{self.name}: not found")
        if r.status_code == 429:
            raise RateLimited(f"{self.name}: provider rate limit (HTTP 429)")
        if r.status_code >= 400:
            raise ProviderError(f"{self.name}: HTTP {r.status_code}: {r.text[:200]}")
        try:
            return r.json()
        except ValueError as e:
            raise ProviderError(f"{self.name}: invalid JSON response") from e
