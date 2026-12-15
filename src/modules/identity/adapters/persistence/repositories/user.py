from psycopg.errors import UniqueViolation
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.identity.adapters.persistence.mappers.user import UserMapper
from src.modules.identity.adapters.persistence.models.user import UserModel
from src.modules.identity.domain.entities.user import User
from src.modules.identity.domain.exceptions import EmailAlreadyInUseError
from src.modules.identity.domain.ports.user_repository import IUserRepository
from src.shared.domain import UserId

_EMAIL_INDEX = "ix_users_email"


class UserRepository(IUserRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, user: User) -> User:
        model = UserMapper.to_model(user)
        # merge: INSERT para entidade nova, UPDATE para existente (add sempre tentaria INSERT)
        model = await self._session.merge(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            # The use cases check the email first; this catches the one taken between the check
            # and the write (two sign-ups at once, or an email change confirmed meanwhile)
            if isinstance(exc.orig, UniqueViolation) and exc.orig.diag.constraint_name == _EMAIL_INDEX:
                raise EmailAlreadyInUseError() from exc
            raise
        return UserMapper.to_domain(model)

    async def get_by_id(self, user_id: UserId) -> User | None:
        stmt = select(UserModel).where(UserModel.id == user_id).where(UserModel.deleted_at.is_(None))
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return UserMapper.to_domain(model) if model else None

    async def get_by_email(self, email: str) -> User | None:
        stmt = select(UserModel).where(UserModel.email == email).where(UserModel.deleted_at.is_(None))
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return UserMapper.to_domain(model) if model else None

    async def delete(self, user_id: UserId) -> None:
        await self._session.execute(delete(UserModel).where(UserModel.id == user_id))
        await self._session.flush()