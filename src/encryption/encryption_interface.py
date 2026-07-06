"""
Origen: utils/encryption/encryption_interface.py
Cambios: ninguno.
"""
from abc import ABC, abstractmethod


class ApiKeyEncryptionInterface(ABC):
    """
    Abstract interface for API key encryption strategies to ensure Open/Closed principle compliance.
    """

    @abstractmethod
    def encrypt(self, plain_text: str) -> str:
        """
        Encrypts the given plain_text string.
        """
        pass

    @abstractmethod
    def decrypt(self, cipher_text: str) -> str:
        """
        Decrypts the given cipher_text string.
        """
        pass
