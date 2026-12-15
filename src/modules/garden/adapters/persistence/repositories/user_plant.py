from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.garden.adapters.persistence.mappers.user_plant import UserPlantMapper
from src.modules.garden.adapters.persistence.models.user_plant import UserPlantModel
from src.modules.garden.domain.entities.user_plant import UserPlant
from src.modules.garden.domain.ports.user_plant_repository import IUserPlantRepository
from src.modules.garden.domain.value_objects.ids import UserPlantId
from src.modules.identification import IdentificationId
from src.shared.adapters import insert_values
from src.shared.domain import UserId


class UserPlantRepository(IUserPlantRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, user_plant: UserPlant) -> UserPlant:
        model = UserPlantMapper.to_model(user_plant)
        # merge: INSERT para entidade nova, UPDATE para existente (add sempre tentaria INSERT)
        model = await self._session.merge(model)
        await self._session.flush()
        return UserPlantMapper.to_domain(model)

    async def add(self, user_plant: UserPlant) -> UserPlant | None:
        stmt = (
            insert(UserPlantModel)
            .values(insert_values(UserPlantMapper.to_model(user_plant)))
            .on_conflict_do_nothing(
                index_elements=[UserPlantModel.identification_id],
                index_where=UserPlantModel.deleted_at.is_(None),
            )
            .returning(UserPlantModel.id)
        )
        if (await self._session.execute(stmt)).scalar_one_or_none() is None:
            return None
        return await self.get_by_id(user_plant.id)

    async def get_by_id(self, user_plant_id: UserPlantId, user_id: UserId | None = None) -> UserPlant | None:
        stmt = (
            select(UserPlantModel)
            .where(UserPlantModel.id == user_plant_id)
            .where(UserPlantModel.deleted_at.is_(None))
        )
        if user_id is not None:
            stmt = stmt.where(UserPlantModel.user_id == user_id)
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return UserPlantMapper.to_domain(model) if model else None

    async def get_for_update(self, user_plant_id: UserPlantId, user_id: UserId) -> UserPlant | None:
        stmt = (
            select(UserPlantModel)
            .where(UserPlantModel.id == user_plant_id)
            .where(UserPlantModel.user_id == user_id)
            .where(UserPlantModel.deleted_at.is_(None))
            .with_for_update()
            # The row as the other transaction committed it, not a copy this session already holds
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        return UserPlantMapper.to_domain(model) if model else None

    async def list_by_user(self, user_id: UserId) -> list[UserPlant]:
        stmt = (
            select(UserPlantModel)
            .where(UserPlantModel.user_id == user_id)
            .where(UserPlantModel.deleted_at.is_(None))
        )
        result = await self._session.execute(stmt)
        return [UserPlantMapper.to_domain(m) for m in result.scalars().all()]

    async def delete(self, user_plant_id: UserPlantId, user_id: UserId) -> bool:
        stmt = (
            select(UserPlantModel)
            .where(UserPlantModel.id == user_plant_id)
            .where(UserPlantModel.user_id == user_id)
            .where(UserPlantModel.deleted_at.is_(None))
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        if model:
            model.deleted_at = datetime.now(UTC)
            await self._session.flush()
            return True
        return False

    async def get_by_identification(self, identification_id: IdentificationId, user_id: UserId) -> UserPlant | None:
        stmt = (
            select(UserPlantModel)
            .where(UserPlantModel.identification_id == identification_id)
            .where(UserPlantModel.user_id == user_id)
            .where(UserPlantModel.deleted_at.is_(None))
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        return UserPlantMapper.to_domain(model) if model else None

    async def count_by_user(self, user_id: UserId) -> int:
        stmt = (
            select(func.count())
            .where(UserPlantModel.user_id == user_id)
            .where(UserPlantModel.deleted_at.is_(None))
        )
        result = await self._session.execute(stmt)
        return result.scalar_one()

    async def list_with_streak_due_before(self, due_before: date) -> list[UserPlant]:
        stmt = (
            select(UserPlantModel)
            .where(UserPlantModel.care_next_due_on < due_before)
            .where(UserPlantModel.streak_count > 0)
            .where(UserPlantModel.deleted_at.is_(None))
            # Same lock order in every run, so two overlapping runs cannot deadlock
            .order_by(UserPlantModel.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        result = await self._session.execute(stmt)
        return [UserPlantMapper.to_domain(m) for m in result.scalars().all()]