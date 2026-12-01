from src.modules.identity.domain.ports.otp_repository import IOtpRepository
from src.modules.identity.domain.services.verification_codes import CODE_TTL_MINUTES
from src.shared.adapters import RedisClient
from src.shared.domain import UserId


class RedisOtpRepository(IOtpRepository):
    _KEY_PREFIX = "otp:"
    _CODE_TTL_SECONDS = CODE_TTL_MINUTES * 60

    def __init__(self, redis: RedisClient) -> None:
        self._redis = redis

    def _key(self, user_id: UserId) -> str:
        return f"{self._KEY_PREFIX}{user_id}"

    def _attempts_key(self, user_id: UserId) -> str:
        return f"{self._KEY_PREFIX}attempts:{user_id}"

    async def save_code(self, user_id: UserId, code: str, expires_in_minutes: int = 15) -> None:
        await self._redis.set(self._key(user_id), code, ttl_seconds=expires_in_minutes * 60)
        await self._redis.delete(self._attempts_key(user_id))

    async def get_active_code_for_user(self, user_id: UserId) -> str | None:
        value = await self._redis.get(self._key(user_id))
        return value.decode() if value else None

    async def consume_code(self, user_id: UserId) -> None:
        await self._redis.delete(self._key(user_id))
        await self._redis.delete(self._attempts_key(user_id))

    async def count_attempt(self, user_id: UserId) -> int:
        # Lives as long as a code can (a new code clears it), never longer
        return await self._redis.increment_with_expiry(self._attempts_key(user_id), self._CODE_TTL_SECONDS)

    async def claim_send_slot(self, user_id: UserId, cooldown_seconds: int) -> bool:
        return await self._redis.set_if_absent(f"{self._KEY_PREFIX}cooldown:{user_id}", "1", cooldown_seconds)
