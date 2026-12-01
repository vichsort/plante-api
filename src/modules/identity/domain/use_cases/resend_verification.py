from dataclasses import dataclass

import structlog

from src.modules.identity.domain.entities.user import User
from src.modules.identity.domain.events import VerificationCodeRequestedEvent
from src.modules.identity.domain.exceptions import InvalidCredentialsError
from src.modules.identity.domain.ports.otp_repository import IOtpRepository
from src.modules.identity.domain.ports.password_hasher import IPasswordHasher
from src.modules.identity.domain.ports.unit_of_work import IIdentityUnitOfWork
from src.modules.identity.domain.services.verification_codes import (
    CODE_EMAIL_COOLDOWN_SECONDS,
)
from src.modules.identity.domain.value_objects.email import normalize_email
from src.shared.domain import IDomainPublisher

log = structlog.stdlib.get_logger()


@dataclass(frozen=True)
class ResendVerificationInputDTO:
    email: str
    password: str


class ResendVerificationUseCase:
    """
    Emails the sign-up code again, for an account that did not confirm in time (the code lasts
    15 minutes, and the sign-up task may have given up). The password proves the address is the
    caller's, so the answer can carry the account id `/auth/verify-email` asks for, and a wrong
    password and an unknown email look the same, as in the login.
    """

    raises = (InvalidCredentialsError,)

    def __init__(
        self,
        uow: IIdentityUnitOfWork,
        otp_repo: IOtpRepository,
        hasher: IPasswordHasher,
        publisher: IDomainPublisher,
        verification_required: bool,
    ) -> None:
        self._uow = uow
        self._otp_repo = otp_repo
        self._hasher = hasher
        self._publisher = publisher
        self._verification_required = verification_required

    async def execute(self, dto: ResendVerificationInputDTO) -> User:
        async with self._uow as uow:
            user = await uow.users.get_by_email(normalize_email(dto.email))

        if not user or not self._hasher.verify(dto.password, user.hashed_password):
            raise InvalidCredentialsError()

        if user.is_verified or not self._verification_required:
            return user

        # Within the cooldown the answer is the same: the email sent a moment ago is on its way
        if await self._otp_repo.claim_send_slot(user.id, CODE_EMAIL_COOLDOWN_SECONDS):
            # The task sends the active code (a new one only if it expired) and retries a mail outage
            await self._publisher.publish(VerificationCodeRequestedEvent.create(user_id=user.id, email=user.email))
            log.info("email.verification_resent", user_id=str(user.id))
        return user
