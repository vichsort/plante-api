"""Reenvio do código: sem ele, quem não confirmou em 15 minutos perdia o e-mail para sempre."""
import pytest

from src.modules.identity.domain.entities.user import User
from src.modules.identity.domain.events import VerificationCodeRequestedEvent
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
    make_user,
)
from src.shared.tests.fakes import RecordingPublisher


def _use_case(
    user: User, otp: InMemoryOtpRepository, publisher: RecordingPublisher, verification_required: bool = True,
) -> ResendVerificationUseCase:
    return ResendVerificationUseCase(
        uow=FakeIdentityUnitOfWork(InMemoryUserRepository(user)), otp_repo=otp, hasher=PlainHasher(),
        publisher=publisher, verification_required=verification_required,
    )


def _dto(email: str = "user@plante.org", password: str = "Secret1password") -> ResendVerificationInputDTO:
    return ResendVerificationInputDTO(email=email, password=password)


async def test_code_email_goes_to_the_task() -> None:
    # Arrange: the first code expired, or its email never arrived
    user = make_user(is_verified=False)
    otp, publisher = InMemoryOtpRepository(), RecordingPublisher()

    # Act
    result = await _use_case(user, otp, publisher).execute(_dto(email=" User@Plante.org "))

    # Assert: the response carries the id `/auth/verify-email` asks for; the task picks the code
    # (the active one, a new one only after it expired) and retries a mail outage
    assert result.id == user.id
    (event,) = publisher.events
    assert isinstance(event, VerificationCodeRequestedEvent)
    assert (event.user_id, event.email) == (user.id, "user@plante.org")


@pytest.mark.parametrize(("email", "password"), [("user@plante.org", "wrong"), ("other@plante.org", "Secret1password")])
async def test_wrong_credentials_send_nothing(email: str, password: str) -> None:
    # Arrange: the password proves the address is the caller's, and an unknown email looks the same
    user = make_user(is_verified=False)
    otp, publisher = InMemoryOtpRepository(), RecordingPublisher()

    # Act & Assert
    with pytest.raises(InvalidCredentialsError):
        await _use_case(user, otp, publisher).execute(_dto(email=email, password=password))
    assert (publisher.events, otp.codes) == ([], {})


async def test_requests_within_the_cooldown_send_one_email() -> None:
    # Arrange: otherwise the route mails an address (maybe not the caller's) as fast as it is called
    user = make_user(is_verified=False)
    otp, publisher = InMemoryOtpRepository(), RecordingPublisher()
    use_case = _use_case(user, otp, publisher)

    # Act
    await use_case.execute(_dto())
    await use_case.execute(_dto())

    # Assert
    assert len(publisher.events) == 1
    assert otp.cooldowns == {user.id: 60}


@pytest.mark.parametrize("verification_required", [True, False])
async def test_nothing_is_sent_when_there_is_nothing_to_verify(verification_required: bool) -> None:
    # Arrange: an already verified account, or verification off
    user = make_user(is_verified=verification_required)
    otp, publisher = InMemoryOtpRepository(), RecordingPublisher()

    # Act
    result = await _use_case(user, otp, publisher, verification_required).execute(_dto())

    # Assert
    assert result.id == user.id
    assert (publisher.events, otp.codes, otp.cooldowns) == ([], {}, {})
