"""
Origen: utils/encryption/fernet_encryptor.py
Cambios:
  - se elimina la dependencia de django.conf.settings.
  - la clave se obtiene del parámetro `key` o de la variable de entorno
    ENCRYPTION_KEY (cargada típicamente vía python-dotenv).
"""
import os
from cryptography.fernet import Fernet

from .encryption_interface import ApiKeyEncryptionInterface


class FernetApiKeyEncryptor(ApiKeyEncryptionInterface):
    """
    Concrete implementation of ApiKeyEncryptionInterface using Fernet symmetric encryption.
    """

    def __init__(self, key: str | None = None):
        """
        Initialize with a key. If no key is provided, it tries to fetch
        'ENCRYPTION_KEY' from the environment.

        Args:
            key (str, optional): Base64-encoded 32-byte Fernet key.
        """
        self.key = key or os.environ.get("ENCRYPTION_KEY")

        if not self.key:
            raise ValueError(
                "Encryption key is missing. Set ENCRYPTION_KEY in .env or pass key=...\n"
                "Generate one with:\n"
                "  python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
            )

        try:
            self.fernet = Fernet(self.key)
        except Exception as e:
            raise ValueError(f"Invalid ENCRYPTION_KEY provided: {e}")

    def encrypt(self, plain_text: str) -> str:
        if not plain_text:
            return ""
        # Fernet works with bytes, so encode input
        encrypted_bytes = self.fernet.encrypt(plain_text.encode('utf-8'))
        # Return as string for storage
        return encrypted_bytes.decode('utf-8')

    def decrypt(self, cipher_text: str) -> str:
        if not cipher_text:
            return ""
        # Fernet expects bytes
        if isinstance(cipher_text, str):
            cipher_bytes = cipher_text.encode('utf-8')
        else:
            cipher_bytes = cipher_text

        decrypted_bytes = self.fernet.decrypt(cipher_bytes)
        return decrypted_bytes.decode('utf-8')
