"""API key storage.

Order of precedence when reading a key:
  1. Environment variable  OPTIONS_LAB_<PROVIDER>_KEY  (e.g. OPTIONS_LAB_TRADIER_KEY)
  2. OS keychain via ``keyring`` (Windows Credential Manager, macOS Keychain,
     Linux Secret Service)
  3. Fallback file ``data/secrets.json`` (permissions 0600) - used only when no
     OS keychain is available; the Settings page shows a warning in that case.

Keys are never written to the main SQLite database and never returned to the
browser (only "configured" + last 4 characters).
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

SERVICE = "options-lab"


class SecretStore:
    def __init__(self, fallback_path: str | Path, use_keyring: bool = True):
        self.fallback_path = Path(fallback_path)
        self._kr = None
        if use_keyring:
            try:
                import keyring
                if _usable_keyring(keyring.get_keyring()):
                    self._kr = keyring
            except Exception:
                self._kr = None

    @property
    def backend(self) -> str:
        return "os_keychain" if self._kr else "file"

    def _env_name(self, provider):
        return f"OPTIONS_LAB_{provider.upper()}_KEY"

    def _read_file(self) -> dict:
        if self.fallback_path.exists():
            try:
                return json.loads(self.fallback_path.read_text())
            except Exception:
                return {}
        return {}

    def _write_file(self, data: dict):
        self.fallback_path.parent.mkdir(parents=True, exist_ok=True)
        self.fallback_path.write_text(json.dumps(data))
        try:
            os.chmod(self.fallback_path, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass

    def get(self, provider: str) -> str | None:
        env = os.environ.get(self._env_name(provider))
        if env:
            return env
        if self._kr:
            try:
                v = self._kr.get_password(SERVICE, provider)
                if v:
                    return v
            except Exception:
                pass
        return self._read_file().get(provider)

    def set(self, provider: str, value: str | None):
        from ..config import KEYS_FROM_ENV_ONLY
        if KEYS_FROM_ENV_ONLY:
            raise ValueError(f"This server reads API keys from environment variables only. Set "
                             f"{self._env_name(provider)} in the hosting dashboard and restart the service.")
        if self._kr:
            try:
                if value:
                    self._kr.set_password(SERVICE, provider, value)
                else:
                    try:
                        self._kr.delete_password(SERVICE, provider)
                    except Exception:
                        pass
                return
            except Exception:
                pass
        data = self._read_file()
        if value:
            data[provider] = value
        else:
            data.pop(provider, None)
        self._write_file(data)

    def describe(self, provider: str) -> dict:
        v = self.get(provider)
        src = None
        if os.environ.get(self._env_name(provider)):
            src = "environment"
        elif v:
            src = self.backend
        return {"configured": bool(v), "last4": v[-4:] if v and len(v) >= 4 else None, "source": src}


def _usable_keyring(kr) -> bool:
    """False for keyring's 'fail'/'null' backends or an empty chainer."""
    name = (type(kr).__module__ + "." + type(kr).__name__).lower()
    if "fail" in name or "null" in name:
        return False
    if "chainer" in name:
        return bool(getattr(kr, "backends", []))
    return True
