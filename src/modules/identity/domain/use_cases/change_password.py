from dataclasses import dataclass

import structlog

from src.modules.identity.domain.exceptions import (
    InvalidCredentialsError,
    WeakPasswordError,
)
from src.modules.identity.domain.policies.password_policy import PasswordPolicy
from src.modules.identity.domain.ports.email_sender import IEmailSender
from src.modules.identity.domain.ports.password_hasher import IPasswordHasher
from src.modules.identity.domain.ports.unit_of_work import IIdentityUnitOfWork
from src.shared.domain import UserId, UserNotFoundError

log = structlog.stdlib.get_logger()

@dataclass(frozen=True)
class ChangePasswordInputDTO:
    user_id: UserId
    current_password: str
    new_password: str


class ChangePasswordUseCase:
    raises = (InvalidCredentialsError, UserNotFoundError, WeakPasswordError)

    def __init__(
        self,
        uow: IIdentityUnitOfWork,
        hasher: IPasswordHasher,
        email_sender: IEmailSender,
    ) -> None:
        self.uow = uow
        self.hasher = hasher
        self.email_sender = email_sender

    async def execute(self, dto: ChangePasswordInputDTO) -> None:
        async with self.uow as uow:
            user = await uow.users.get_by_id(dto.user_id)
            if user is None:
                raise UserNotFoundError(user_id=dto.user_id)

            if not self.hasher.verify(dto.current_password, user.hashed_password):
                raise InvalidCredentialsError()

            PasswordPolicy.enforce_strong(dto.new_password)

            if self.hasher.verify(dto.new_password, user.hashed_password):
                raise WeakPasswordError("The new password must differ from the current one.")

            new_hash = self.hasher.hash(dto.new_password)
            user.change_password(new_hashed_password=new_hash)

            await uow.users.save(user)
            await uow.commit()

        # Best effort: the password is already changed, so a mail outage must not answer an error
        try:
            await self.email_sender.send_password_changed_notice(to_email=user.email)
        except Exception as exc:
            log.error("email.password_notice_failed", user_id=str(user.id), error=type(exc).__name__)

