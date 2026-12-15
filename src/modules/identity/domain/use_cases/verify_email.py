from dataclasses import dataclass

from src.modules.identity.domain.exceptions import (
    EmailAlreadyInUseError,
    InvalidVerificationCodeError,
    TooManyCodeAttemptsError,
)
from src.modules.identity.domain.ports.otp_repository import IOtpRepository
from src.modules.identity.domain.ports.unit_of_work import IIdentityUnitOfWork
from src.modules.identity.domain.services.verification_codes import MAX_CODE_ATTEMPTS
from src.modules.identity.domain.value_objects.verification_code import VerificationCode
from src.shared.domain import UserId, UserNotFoundError


@dataclass(frozen=True)
class VerifyEmailInputDTO:
    user_id: UserId
    raw_code: str

class VerifyEmailUseCase:
    """
    Confirma o código enviado por e-mail. Serve ao cadastro (verifica a conta) e à troca de e-mail
    (o endereço pendente vira o e-mail da conta).
    """

    raises = (EmailAlreadyInUseError, InvalidVerificationCodeError, TooManyCodeAttemptsError, UserNotFoundError)

    def __init__(
        self,
        uow: IIdentityUnitOfWork,
        otp_repo: IOtpRepository,
    ) -> None:
        self.uow = uow
        self.otp_repo = otp_repo

    async def execute(self, dto: VerifyEmailInputDTO) -> None:
        async with self.uow as uow:
            user = await uow.users.get_by_id(dto.user_id)
            if not user:
                raise UserNotFoundError(user_id=dto.user_id)

            if user.is_verified and user.pending_email is None:
                return

            try:
                submitted_code = VerificationCode(dto.raw_code)
            except ValueError as e:
                raise InvalidVerificationCodeError() from e

            expected_code_str = await self.otp_repo.get_active_code_for_user(user.id)
            if not expected_code_str:
                raise InvalidVerificationCodeError()
            # Counted before comparing, so parallel guesses cannot get past the limit. The last
            # wrong one discards the code, so a resend brings a new one instead of the spent one.
            attempts = await self.otp_repo.count_attempt(user.id)
            if attempts > MAX_CODE_ATTEMPTS or submitted_code.raw_code != expected_code_str:
                if attempts >= MAX_CODE_ATTEMPTS:
                    await self.otp_repo.consume_code(user.id)
                    raise TooManyCodeAttemptsError()
                raise InvalidVerificationCodeError()

            if user.pending_email is not None:
                # Outra conta pode ter ficado com o endereço desde o pedido de troca
                if await uow.users.get_by_email(user.pending_email):
                    raise EmailAlreadyInUseError()
                user.confirm_email_change()
            else:
                user.verify_email()
            await uow.users.save(user)
            await uow.commit()

        # O código só é consumido depois que a verificação foi gravada
        await self.otp_repo.consume_code(user.id)
