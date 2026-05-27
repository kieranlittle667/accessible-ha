"""Store Home Assistant refresh tokens through the operating system vault."""

from __future__ import annotations


class CredentialStoreUnavailable(RuntimeError):
    pass


class CredentialStore:
    """Persist Home Assistant credentials directly in the OS credential vault.

    Browser OAuth will retain refresh tokens; the development connection flow
    may retain a user-supplied API token. This class deliberately has no
    filesystem storage path.
    """

    SERVICE_NAME = "Accessible Home Assistant"
    API_TOKEN_PREFIX = "api-token:"

    def _keyring(self):
        try:
            import keyring
        except ImportError as error:
            raise CredentialStoreUnavailable(
                "The keyring package is required to store login credentials securely."
            ) from error
        return keyring

    def save_refresh_token(self, instance_url: str, refresh_token: str) -> None:
        if not refresh_token:
            raise ValueError("A blank refresh token cannot be stored.")
        self._keyring().set_password(self.SERVICE_NAME, instance_url, refresh_token)

    def load_refresh_token(self, instance_url: str) -> str | None:
        return self._keyring().get_password(self.SERVICE_NAME, instance_url)

    def delete_refresh_token(self, instance_url: str) -> None:
        self._keyring().delete_password(self.SERVICE_NAME, instance_url)

    def save_api_token(self, instance_url: str, token: str) -> None:
        """Save a manually supplied HA API token in the OS vault, not a file."""
        if not token:
            raise ValueError("A blank API token cannot be stored.")
        self._keyring().set_password(
            self.SERVICE_NAME,
            f"{self.API_TOKEN_PREFIX}{instance_url}",
            token,
        )

    def load_api_token(self, instance_url: str) -> str | None:
        return self._keyring().get_password(
            self.SERVICE_NAME,
            f"{self.API_TOKEN_PREFIX}{instance_url}",
        )

    def delete_api_token(self, instance_url: str) -> None:
        self._keyring().delete_password(
            self.SERVICE_NAME,
            f"{self.API_TOKEN_PREFIX}{instance_url}",
        )
