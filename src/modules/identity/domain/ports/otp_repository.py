from abc import ABC, abstractmethod

from src.shared.domain import UserId


class IOtpRepository(ABC):
    """
    Porta de saída para armazenamento de senhas de uso único (OTPs).
    Isola o Domínio da tecnologia de cache (ex: Redis ou Memcached).
    """

    @abstractmethod
    async def save_code(self, user_id: UserId, code: str, expires_in_minutes: int = 15) -> None:
        """Salva um novo código de verificação para o usuário com um tempo de expiração."""
        ...

    @abstractmethod
    async def get_active_code_for_user(self, user_id: UserId) -> str | None:
        """
        Busca o código ativo do usuário. 
        Retorna None se o código não existir ou já tiver expirado.
        """
        ...

    @abstractmethod
    async def consume_code(self, user_id: UserId) -> None:
        """
        Deleta/Invalida o código após o uso bem-sucedido, 
        garantindo que ele não possa ser usado duas vezes.
        """
        ...

    @abstractmethod
    async def count_attempt(self, user_id: UserId) -> int:
        """
        Counts one more attempt at the active code and returns the total so far. Saving a new code
        starts over, and the count expires with the code. Atomic across processes.
        """
        ...

    @abstractmethod
    async def claim_send_slot(self, user_id: UserId, cooldown_seconds: int) -> bool:
        """
        Claims the right to email this user a code, once per cooldown: true if claimed, false if
        an email went out less than `cooldown_seconds` ago. Atomic across processes.
        """
        ...