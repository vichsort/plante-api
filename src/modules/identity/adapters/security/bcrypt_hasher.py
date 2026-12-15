import bcrypt

from src.modules.identity.domain.policies.password_policy import MAX_PASSWORD_BYTES
from src.modules.identity.domain.ports.password_hasher import IPasswordHasher


class BcryptHasher(IPasswordHasher):

    def hash(self, plain_password: str) -> str:
        return bcrypt.hashpw(plain_password.encode(), bcrypt.gensalt()).decode()

    def verify(self, plain_password: str, hashed_password: str) -> bool:
        password = plain_password.encode()
        # bcrypt refuses it, and no stored password is that long (the policy): simply wrong
        if len(password) > MAX_PASSWORD_BYTES:
            return False
        return bcrypt.checkpw(password, hashed_password.encode())