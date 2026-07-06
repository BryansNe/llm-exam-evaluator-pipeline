"""
Origen: utils/encryption/__init__.py
Cambios: ninguno funcional.
"""
from .encryption_interface import ApiKeyEncryptionInterface
from .fernet_encryptor import FernetApiKeyEncryptor


def get_api_key_encryptor() -> ApiKeyEncryptionInterface:
    """
    Factory method to get the configured encryption strategy.
    Currently returns FernetApiKeyEncryptor.
    """
    return FernetApiKeyEncryptor()


__all__ = ['ApiKeyEncryptionInterface', 'FernetApiKeyEncryptor', 'get_api_key_encryptor']
