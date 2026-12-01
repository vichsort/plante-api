"""Troca de e-mail: o endereço novo só vale depois do código (antes trocava na hora e trancava a conta)."""
import pytest

from src.modules.identity.domain.events import VerificationCodeRequestedEvent
from src.modules.identity.domain.exceptions import (
    EmailAlreadyInUseError,
    InvalidCredentialsError,
    InvalidVerificationCodeError,
    TooManyCodeAttemptsError,
)
from src.modules.identity.domain.services.verification_codes import MAX_CODE_ATTEMPTS
from src.modules.identity.domain.use_cases.change_email import (
    ChangeEmailInputDTO,
    ChangeEmailUseCase,
)
from src.modules.identity.domain.use_cases.verify_email import (
    VerifyEmailInputDTO,
    VerifyEmailUseCase,
)
from src.modules.identity.tests.fakes import (
    FakeIdentityUnitOfWork,
    InMemoryOtpRepository,
    InMemoryUserRepository,
    PlainHasher,
    make_user,
)
from src.shared.domain import RateLimitExceededError
from src.shared.tests.fakes import RecordingPublisher

CODE = "PLA1234567"  # formato válido: 1+2+3+5+6+7 = 24, dígito verificador 4


def _code_emails(publisher: RecordingPublisher) -> list[VerificationCodeRequestedEvent]:
    return [event for event in publisher.events if isinstance(event, VerificationCodeRequestedEvent)]


async def test_requesting_a_change_keeps_the_current_email_working() -> None:
    # Arrange
    user = make_user(email="atual@plante.org")
    otp, publisher = InMemoryOtpRepository(), RecordingPublisher()
    use_case = ChangeEmailUseCase(
        uow=FakeIdentityUnitOfWork(InMemoryUserRepository(user)), otp_repo=otp, hasher=PlainHasher(), publisher=publisher,
        verification_required=True,
    )

    # Act
    await use_case.execute(ChangeEmailInputDTO(user_id=user.id, current_password="Secret1password", new_email="Novo@Plante.org"))

    # Assert
    assert (user.email, user.pending_email, user.is_verified) == ("atual@plante.org", "novo@plante.org", True)
    # The code is saved now; the task emails it to the new address (and retries a mail outage)
    assert otp.codes[user.id]
    (event,) = publisher.events
    assert isinstance(event, VerificationCodeRequestedEvent)
    assert (event.user_id, event.email) == (user.id, "novo@plante.org")


async def test_a_second_change_within_the_cooldown_is_refused_and_sends_nothing() -> None:
    # Arrange: otherwise the route mails any address (and spends the provider's quota) as fast
    # as it is called
    user = make_user(email="atual@plante.org")
    otp, publisher = InMemoryOtpRepository(), RecordingPublisher()
    use_case = ChangeEmailUseCase(
        uow=FakeIdentityUnitOfWork(InMemoryUserRepository(user)), otp_repo=otp, hasher=PlainHasher(), publisher=publisher,
        verification_required=True,
    )
    await use_case.execute(ChangeEmailInputDTO(user_id=user.id, current_password="Secret1password", new_email="a@plante.org"))

    # Act & Assert
    with pytest.raises(RateLimitExceededError):
        await use_case.execute(ChangeEmailInputDTO(user_id=user.id, current_password="Secret1password", new_email="b@plante.org"))
    assert user.pending_email == "a@plante.org"
    assert [event.email for event in _code_emails(publisher)] == ["a@plante.org"]


async def test_wrong_password_does_not_start_a_change() -> None:
    # Arrange
    user = make_user(email="atual@plante.org")
    publisher = RecordingPublisher()
    use_case = ChangeEmailUseCase(
        uow=FakeIdentityUnitOfWork(InMemoryUserRepository(user)), otp_repo=InMemoryOtpRepository(), hasher=PlainHasher(),
        publisher=publisher, verification_required=True,
    )

    # Act & Assert
    with pytest.raises(InvalidCredentialsError):
        await use_case.execute(ChangeEmailInputDTO(user_id=user.id, current_password="wrong", new_email="novo@plante.org"))
    assert (user.pending_email, publisher.events) == (None, [])


async def test_without_verification_the_new_email_applies_at_once() -> None:
    # Arrange: nobody could receive the code
    user = make_user(email="atual@plante.org")
    otp, publisher = InMemoryOtpRepository(), RecordingPublisher()
    use_case = ChangeEmailUseCase(
        uow=FakeIdentityUnitOfWork(InMemoryUserRepository(user)), otp_repo=otp, hasher=PlainHasher(), publisher=publisher,
        verification_required=False,
    )

    # Act
    await use_case.execute(ChangeEmailInputDTO(user_id=user.id, current_password="Secret1password", new_email="novo@plante.org"))

    # Assert
    assert (user.email, user.pending_email) == ("novo@plante.org", None)
    assert (publisher.events, otp.codes) == ([], {})


async def test_code_confirms_the_pending_email() -> None:
    # Arrange
    user = make_user(email="atual@plante.org")
    user.request_email_change("novo@plante.org")
    otp = InMemoryOtpRepository()
    otp.codes[user.id] = CODE
    uow = FakeIdentityUnitOfWork(InMemoryUserRepository(user))

    # Act
    await VerifyEmailUseCase(uow=uow, otp_repo=otp).execute(VerifyEmailInputDTO(user_id=user.id, raw_code="PLA-123-4-567"))

    # Assert
    assert (user.email, user.pending_email, user.is_verified) == ("novo@plante.org", None, True)
    assert uow.commits == 1
    assert user.id not in otp.codes


async def test_address_taken_meanwhile_is_not_confirmed() -> None:
    # Arrange
    user = make_user(email="atual@plante.org")
    user.request_email_change("novo@plante.org")
    otp = InMemoryOtpRepository()
    otp.codes[user.id] = CODE
    uow = FakeIdentityUnitOfWork(InMemoryUserRepository(user, make_user(email="novo@plante.org")))

    # Act & Assert
    with pytest.raises(EmailAlreadyInUseError):
        await VerifyEmailUseCase(uow=uow, otp_repo=otp).execute(VerifyEmailInputDTO(user_id=user.id, raw_code=CODE))
    assert (user.email, uow.commits) == ("atual@plante.org", 0)


async def test_wrong_code_does_not_verify() -> None:
    # Arrange
    user = make_user(is_verified=False)
    otp = InMemoryOtpRepository()
    otp.codes[user.id] = CODE
    uow = FakeIdentityUnitOfWork(InMemoryUserRepository(user))

    # Act & Assert: formato válido, mas não é o código enviado
    with pytest.raises(InvalidVerificationCodeError):
        await VerifyEmailUseCase(uow=uow, otp_repo=otp).execute(VerifyEmailInputDTO(user_id=user.id, raw_code="PLA0000000"))
    assert user.is_verified is False


async def test_code_is_discarded_after_too_many_attempts() -> None:
    # Arrange: five wrong guesses at the code
    user = make_user(is_verified=False)
    otp = InMemoryOtpRepository()
    otp.codes[user.id] = CODE
    verify = VerifyEmailUseCase(uow=FakeIdentityUnitOfWork(InMemoryUserRepository(user)), otp_repo=otp)
    for _ in range(MAX_CODE_ATTEMPTS - 1):
        with pytest.raises(InvalidVerificationCodeError):
            await verify.execute(VerifyEmailInputDTO(user_id=user.id, raw_code="PLA0000000"))
    # The last allowed wrong guess says so: the client asks for a new code
    with pytest.raises(TooManyCodeAttemptsError):
        await verify.execute(VerifyEmailInputDTO(user_id=user.id, raw_code="PLA0000000"))
    assert user.id not in otp.codes  # a resend now brings a new code, not the spent one

    # Act & Assert: even the right code is refused now; a new one has to be requested
    with pytest.raises(InvalidVerificationCodeError):
        await verify.execute(VerifyEmailInputDTO(user_id=user.id, raw_code=CODE))
    assert user.is_verified is False


async def test_right_code_on_the_last_allowed_attempt_verifies() -> None:
    # Arrange
    user = make_user(is_verified=False)
    otp = InMemoryOtpRepository()
    otp.codes[user.id] = CODE
    verify = VerifyEmailUseCase(uow=FakeIdentityUnitOfWork(InMemoryUserRepository(user)), otp_repo=otp)
    for _ in range(MAX_CODE_ATTEMPTS - 1):
        with pytest.raises(InvalidVerificationCodeError):
            await verify.execute(VerifyEmailInputDTO(user_id=user.id, raw_code="PLA0000000"))

    # Act
    await verify.execute(VerifyEmailInputDTO(user_id=user.id, raw_code=CODE))

    # Assert
    assert user.is_verified is True


async def test_guess_past_the_limit_is_refused_even_while_the_code_is_still_there() -> None:
    # Arrange: parallel guesses counted past the limit before any of them discarded the code
    user = make_user(is_verified=False)
    otp = InMemoryOtpRepository()
    otp.codes[user.id] = CODE
    otp.attempts[user.id] = MAX_CODE_ATTEMPTS
    verify = VerifyEmailUseCase(uow=FakeIdentityUnitOfWork(InMemoryUserRepository(user)), otp_repo=otp)

    # Act & Assert: even the right code
    with pytest.raises(TooManyCodeAttemptsError):
        await verify.execute(VerifyEmailInputDTO(user_id=user.id, raw_code=CODE))
    assert user.is_verified is False
    assert user.id not in otp.codes


async def test_each_change_gets_a_new_code() -> None:
    # Arrange: a code already emailed (to the sign-up address, or an earlier change) must not
    # confirm the new address
    user = make_user(email="atual@plante.org")
    otp = InMemoryOtpRepository()
    otp.codes[user.id] = CODE
    use_case = ChangeEmailUseCase(
        uow=FakeIdentityUnitOfWork(InMemoryUserRepository(user)), otp_repo=otp, hasher=PlainHasher(),
        publisher=RecordingPublisher(), verification_required=True,
    )

    # Act
    await use_case.execute(ChangeEmailInputDTO(user_id=user.id, current_password="Secret1password", new_email="novo@plante.org"))

    # Assert
    assert otp.codes[user.id] != CODE
