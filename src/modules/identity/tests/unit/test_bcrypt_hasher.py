"""The real bcrypt: it refuses more than 72 bytes, which used to turn a login into a 500."""
from src.modules.identity.adapters.security.bcrypt_hasher import BcryptHasher


def test_hash_verifies_only_the_same_password() -> None:
    # Arrange
    hasher = BcryptHasher()

    # Act
    hashed = hasher.hash("Senha1segura")

    # Assert
    assert hasher.verify("Senha1segura", hashed)
    assert not hasher.verify("Senha1errada", hashed)


def test_password_over_72_bytes_is_simply_wrong() -> None:
    # Arrange: no stored password can be that long (the policy refuses it), so it never matches
    hasher = BcryptHasher()
    hashed = hasher.hash("Senha1segura")

    # Act
    matches = hasher.verify("Senha1" + "é" * 40, hashed)

    # Assert
    assert matches is False
