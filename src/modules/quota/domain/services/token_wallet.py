from abc import ABC, abstractmethod
from datetime import datetime

from src.modules.quota.domain.entities.quota import Quota
from src.modules.quota.domain.policies.quota_policy import (
    QuotaPolicy,
)
from src.modules.quota.domain.ports.unit_of_work import IQuotaUnitOfWork
from src.modules.quota.domain.value_objects.level import FeatureCost
from src.shared.domain import LocalCalendar, UserId


class ITokenWallet(ABC):
    """
    A cota diária de tokens, para quem consome IA. Ela protege os créditos dos provedores, então é
    regra de verdade. O uso esperado:

    1. conferir o saldo (`ensure_can_*`) antes de tudo: barato, sem trava, recusa cedo;
    2. **reservar** com `charge`, numa transação curta de quem chama, **antes** da chamada paga: o
       saldo é conferido de novo com a linha travada, então duas requisições simultâneas nunca
       gastam o mesmo último token;
    3. chamar os provedores fora da transação;
    4. se a entrega falhar sem culpa do usuário (provedor fora, armazenamento), `refund`.
    """

    @abstractmethod
    async def ensure_can_identify(self, user_id: UserId, now: datetime) -> None:
        """Lança `DailyQuotaExceededError` sem saldo para uma identificação."""
        ...

    @abstractmethod
    async def ensure_can_diagnose(self, user_id: UserId, now: datetime) -> None:
        """Lança `DailyQuotaExceededError` sem saldo para o diagnóstico básico."""
        ...

    @abstractmethod
    async def can_enrich_diagnosis(self, user_id: UserId, now: datetime) -> bool:
        """Cabem o diagnóstico e o complemento do Gemini?"""
        ...

    @abstractmethod
    async def charge(self, user_id: UserId, cost: FeatureCost, now: datetime) -> None:
        """
        Confere e cobra com a linha travada, na transação de quem chama. Lança
        `DailyQuotaExceededError` se não couber e `UserNotFoundError` se o usuário não tem conta.
        """
        ...

    @abstractmethod
    async def refund(self, user_id: UserId, cost: FeatureCost, charged_at: datetime) -> None:
        """Devolve uma cobrança de `charged_at` (só no mesmo dia local), na transação de quem chama."""
        ...


class TokenWallet(ITokenWallet):
    def __init__(self, uow: IQuotaUnitOfWork, calendar: LocalCalendar, policy: QuotaPolicy) -> None:
        self.uow = uow
        self.calendar = calendar
        self.policy = policy

    async def ensure_can_identify(self, user_id: UserId, now: datetime) -> None:
        self.policy.enforce_can_identify_plant(await self._current(user_id), now, self.calendar.date_of(now))

    async def ensure_can_diagnose(self, user_id: UserId, now: datetime) -> None:
        self.policy.enforce_can_diagnose(await self._current(user_id), now, self.calendar.date_of(now))

    async def can_enrich_diagnosis(self, user_id: UserId, now: datetime) -> bool:
        return self.policy.can_enrich_diagnosis(await self._current(user_id), now, self.calendar.date_of(now))

    async def charge(self, user_id: UserId, cost: FeatureCost, now: datetime) -> None:
        async with self.uow as uow:
            # Service não faz commit: fora de uma transação de quem chama, a cobrança se perderia
            if not uow.joined:
                raise RuntimeError("TokenWallet.charge must be called inside the caller's unit of work.")
            today = self.calendar.date_of(now)
            quota = await uow.quotas.lock(user_id)
            # Again under the lock: the check before the lock may be stale by now
            self.policy.enforce_can_spend(quota, cost, now, today)
            quota.consume_tokens(cost, today)
            await uow.quotas.save(quota)

    async def refund(self, user_id: UserId, cost: FeatureCost, charged_at: datetime) -> None:
        async with self.uow as uow:
            if not uow.joined:
                raise RuntimeError("TokenWallet.refund must be called inside the caller's unit of work.")
            quota = await uow.quotas.lock(user_id)
            quota.refund_tokens(cost, self.calendar.date_of(charged_at))
            await uow.quotas.save(quota)

    async def _current(self, user_id: UserId) -> Quota:
        async with self.uow as uow:
            return await uow.quotas.get(user_id) or Quota.standard_for(user_id)
