from dataclasses import dataclass

import structlog

from src.modules.identity.domain.entities.user import User
from src.modules.identity.domain.exceptions import InvalidCredentialsError
from src.modules.identity.domain.ports.email_sender import IEmailSender
from src.modules.identity.domain.ports.otp_repository import IOtpRepository
from src.modules.identity.domain.ports.password_hasher import IPasswordHasher
from src.modules.identity.domain.ports.unit_of_work import IIdentityUnitOfWork
from src.modules.identity.domain.services.verification_codes import code_to_send
from src.modules.identity.domain.value_objects.email import normalize_email

log = structlog.stdlib.get_logger()

# One email per account per minute: the route must not become a way to flood an address
RESEND_COOLDOWN_SECONDS = 60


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
        email_sender: IEmailSender,
        verification_required: bool,
    ) -> None:
        self._uow = uow
        self._otp_repo = otp_repo
        self._hasher = hasher
        self._email_sender = email_sender
        self._verification_required = verification_required

    async def execute(self, dto: ResendVerificationInputDTO) -> User:
        async with self._uow as uow:
            user = await uow.users.get_by_email(normalize_email(dto.email))

        if not user or not self._hasher.verify(dto.password, user.hashed_password):
            raise InvalidCredentialsError()

        if user.is_verified or not self._verification_required:
            return user

        # Within the cooldown the answer is the same: the email sent a moment ago is on its way
        if await self._otp_repo.claim_send_slot(user.id, RESEND_COOLDOWN_SECONDS):
            code = await code_to_send(self._otp_repo, user.id)
            await self._email_sender.send_verification_code(to_email=user.email, code=code)
            log.info("email.verification_resent", user_id=str(user.id))
        return user
