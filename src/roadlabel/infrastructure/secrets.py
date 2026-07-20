"""Secret storage adapters. Plaintext is never returned through DTOs."""

from __future__ import annotations

from typing import Protocol


class SecretStore(Protocol):
    def set(self, reference: str, secret: str) -> None: ...
    def get(self, reference: str) -> str | None: ...
    def delete(self, reference: str) -> None: ...


class MemorySecretStore:
    """Test-only secret store injected at the service boundary."""

    def __init__(self) -> None:
        self._values: dict[str, str] = {}

    def set(self, reference: str, secret: str) -> None:
        self._values[reference] = secret

    def get(self, reference: str) -> str | None:
        return self._values.get(reference)

    def delete(self, reference: str) -> None:
        self._values.pop(reference, None)

    def exists(self, reference: str) -> bool:
        return reference in self._values


class KeyringSecretStore:
    """Windows Credential Manager adapter loaded lazily."""

    SERVICE = "RoadLabelStudio"

    def set(self, reference: str, secret: str) -> None:
        import keyring
        keyring.set_password(self.SERVICE, reference, secret)

    def get(self, reference: str) -> str | None:
        import keyring
        return keyring.get_password(self.SERVICE, reference)

    def delete(self, reference: str) -> None:
        import keyring
        try:
            keyring.delete_password(self.SERVICE, reference)
        except keyring.errors.PasswordDeleteError:
            pass

    def exists(self, reference: str) -> bool:
        return self.get(reference) is not None
