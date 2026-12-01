from abc import ABC, abstractmethod
from datetime import date

from src.modules.garden.domain.entities.user_plant import UserPlant
from src.modules.garden.domain.value_objects.ids import UserPlantId
from src.modules.identification import IdentificationId
from src.shared.domain import UserId


class IUserPlantRepository(ABC):
    @abstractmethod
    async def save(self, user_plant: UserPlant) -> UserPlant:
        ...

    @abstractmethod
    async def add(self, user_plant: UserPlant) -> UserPlant | None:
        """
        Inserts a new plant, or returns None when an active plant already comes from the same
        identification (a concurrent add got there first).
        """
        ...

    @abstractmethod
    async def get_by_id(self, user_plant_id: UserPlantId, user_id: UserId | None = None) -> UserPlant | None:
        ...

    @abstractmethod
    async def get_for_update(self, user_plant_id: UserPlantId, user_id: UserId) -> UserPlant | None:
        """
        Like `get_by_id`, but locks the row until the caller commits, so a watering and the daily
        streak cron never save over each other.
        """
        ...

    @abstractmethod
    async def list_by_user(self, user_id: UserId) -> list[UserPlant]:
        ...

    @abstractmethod
    async def delete(self, user_plant_id: UserPlantId, user_id: UserId) -> bool:
        ...

    @abstractmethod
    async def count_by_user(self, user_id: UserId) -> int:
        """Plantas ativas no jardim (as apagadas não contam para o limite do plano)."""
        ...

    @abstractmethod
    async def get_by_identification(self, identification_id: IdentificationId, user_id: UserId) -> UserPlant | None:
        """Planta ativa criada a partir da identificação, se houver."""
        ...

    @abstractmethod
    async def list_with_streak_due_before(self, due_before: date) -> list[UserPlant]:
        """
        Plantas com sequência em andamento e vencimento anterior a `due_before`, locked until the
        caller commits (a watering in progress is waited for, and then read as it saved).
        """
        ...
