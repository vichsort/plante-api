"""Reenvio do código: sem ele, quem não confirmou em 15 minutos perdia o e-mail para sempre."""
import pytest

from src.modules.identity.domain.entities.user import User
from src.modules.identity.domain.exceptions import InvalidCredentialsError
from src.modules.identity.domain.use_cases.resend_verification import (
    ResendVerificationInputDTO,
    ResendVerificationUseCase,
)
from src.modules.identity.tests.fakes import (
    FakeIdentityUnitOfWork,
    InMemoryOtpRepository,
    InMemoryUserRepository,
    PlainHasher,
    RecordingEmailSender,
    make_user,
)

CODE = "PLA1234567"


def _use_case(
    user: User, otp: InMemoryOtpRepository, sender: RecordingEmailSender, verification_required: bool = True,
) -> ResendVerificationUseCase:
    return ResendVerificationUseCase(
        uow=FakeIdentityUnitOfWork(InMemoryUserRepository(user)), otp_repo=otp, hasher=PlainHasher(),
        email_sender=sender, verification_required=verification_required,
    )


def _dto(email: str = "user@plante.org", password: str = "Secret1password") -> ResendVerificationInputDTO:
    return ResendVerificationInputDTO(email=email, password=password)


async def test_expired_code_is_replaced_and_emailed() -> None:
    # Arrange: the first code expired before the user opened the email
    user = make_user(is_verified=False)
    otp, sender = InMemoryOtpRepository(), RecordingEmailSender()

    # Act
    result = await _use_case(user, otp, sender).execute(_dto(email=" User@Plante.org "))

    # Assert: the response carries the id `/auth/verify-email` asks for
    assert result.id == user.id
    assert sender.sent == [("user@plante.org", otp.codes[user.id])]


async def test_active_code_is_sent_again_unchanged() -> None:
    # Arrange: a new code would make the first email useless
    user = make_user(is_verified=False)
    otp, sender = InMemoryOtpRepository(), RecordingEmailSender()
    otp.codes[user.id] = CODE

    # Act
    await _use_case(user, otp, sender).execute(_dto())

    # Assert
    assert sender.sent == [("user@plante.org", CODE)]


@pytest.mark.parametrize(("email", "password"), [("user@plante.org", "wrong"), ("other@plante.org", "Secret1password")])
async def test_wrong_credentials_send_nothing(email: str, password: str) -> None:
    # Arrange: the password proves the address is the caller's, and an unknown email looks the same
    user = make_user(is_verified=False)
    otp, sender = InMemoryOtpRepository(), RecordingEmailSender()

    # Act & Assert
    with pytest.raises(InvalidCredentialsError):
        await _use_case(user, otp, sender).execute(_dto(email=email, password=password))
    assert (sender.sent, otp.codes) == ([], {})


async def test_requests_within_the_cooldown_send_one_email() -> None:
    # Arrange: otherwise the route mails an address (maybe not the caller's) as fast as it is called
    user = make_user(is_verified=False)
    otp, sender = InMemoryOtpRepository(), RecordingEmailSender()
    use_case = _use_case(user, otp, sender)

    # Act
    await use_case.execute(_dto())
    await use_case.execute(_dto())

    # Assert
    assert len(sender.sent) == 1
    assert otp.cooldowns == {user.id: 60}


@pytest.mark.parametrize("verification_required", [True, False])
async def test_nothing_is_sent_when_there_is_nothing_to_verify(verification_required: bool) -> None:
    # Arrange: an already verified account, or verification off
    user = make_user(is_verified=verification_required)
    otp, sender = InMemoryOtpRepository(), RecordingEmailSender()

    # Act
    result = await _use_case(user, otp, sender, verification_required).execute(_dto())

    # Assert
    assert result.id == user.id
    assert (sender.sent, otp.codes, otp.cooldowns) == ([], {}, {})
