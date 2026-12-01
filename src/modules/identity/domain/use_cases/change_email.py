from dataclasses import dataclass

from src.modules.identity.domain.events import VerificationCodeRequestedEvent
from src.modules.identity.domain.exceptions import (
    EmailAlreadyInUseError,
    InvalidCredentialsError,
)
from src.modules.identity.domain.ports.otp_repository import IOtpRepository
from src.modules.identity.domain.ports.password_hasher import IPasswordHasher
from src.modules.identity.domain.ports.unit_of_work import IIdentityUnitOfWork
from src.modules.identity.domain.services.verification_codes import (
    CODE_EMAIL_COOLDOWN_SECONDS,
)
from src.modules.identity.domain.value_objects.email import normalize_email
from src.modules.identity.domain.value_objects.verification_code import VerificationCode
from src.shared.domain import (
    IDomainPublisher,
    RateLimitExceededError,
    UserId,
    UserNotFoundError,
)


@dataclass(frozen=True)
class ChangeEmailInputDTO:
    user_id: UserId
    current_password: str
    new_email: str

class ChangeEmailUseCase:
    raises = (EmailAlreadyInUseError, InvalidCredentialsError, RateLimitExceededError, UserNotFoundError)

    def __init__(
        self,
        uow: IIdentityUnitOfWork,
        otp_repo: IOtpRepository,
        hasher: IPasswordHasher,
        publisher: IDomainPublisher,
        verification_required: bool,
    ) -> None:
        self.uow = uow
        self.otp_repo = otp_repo
        self.hasher = hasher
        self.publisher = publisher
        self.verification_required = verification_required

    async def execute(self, dto: ChangeEmailInputDTO) -> None:
        new_email = normalize_email(dto.new_email)

        async with self.uow as uow:
            user = await uow.users.get_by_id(dto.user_id)
            if user is None:
                raise UserNotFoundError(user_id=dto.user_id)

            if not self.hasher.verify(dto.current_password, user.hashed_password):
                raise InvalidCredentialsError()

            existing = await uow.users.get_by_email(new_email)
            if existing is not None:
                raise EmailAlreadyInUseError()

            # Refused before anything changes, so the pending address stays the one that got the code
            if self.verification_required and not await self.otp_repo.claim_send_slot(
                user.id, CODE_EMAIL_COOLDOWN_SECONDS,
            ):
                raise RateLimitExceededError(limit=1, retry_after_seconds=CODE_EMAIL_COOLDOWN_SECONDS)

            user.request_email_change(new_email=new_email)
            if not self.verification_required:
                # Nobody can receive the code: the new address applies at once
                user.confirm_email_change()
            await uow.users.save(user)
            await uow.commit()

        if not self.verification_required:
            return
        # Always a new code: one already emailed (to the sign-up address, or to an earlier change)
        # must not confirm this address. The task delivers it and retries a mail outage.
        await self.otp_repo.save_code(user_id=user.id, code=VerificationCode.generate().raw_code)
        await self.publisher.publish(VerificationCodeRequestedEvent.create(user_id=user.id, email=new_email))
