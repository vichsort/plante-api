from datetime import UTC, datetime
from uuid import uuid4

from src.modules.identity.domain.entities.user import User
from src.modules.identity.domain.events import (
    UserRegisteredEvent,
    VerificationCodeRequestedEvent,
)
from src.modules.identity.tests.fakes import (
    FakeIdentityUnitOfWork,
    InMemoryOtpRepository,
    InMemoryUserRepository,
    RecordingEmailSender,
    make_user,
)
from src.modules.identity.workers.tasks import (
    SEND_VERIFICATION_EMAIL_TASK,
    route_event,
    send_verification_email_task,
)
from src.shared.adapters import TaskCall
from src.shared.domain import DomainEvent, UserId


def _unconfirmed() -> User:
    return make_user(email="user@plante.org", is_verified=False)


async def _run(user: User, email: str, otp: InMemoryOtpRepository, sender: RecordingEmailSender) -> None:
    await send_verification_email_task(
        str(user.id), email, otp_repo=otp, email_sender=sender, uow=FakeIdentityUnitOfWork(InMemoryUserRepository(user)),
    )


async def test_task_saves_a_new_code_and_emails_it() -> None:
    # Arrange
    user = _unconfirmed()
    otp, sender = InMemoryOtpRepository(), RecordingEmailSender()

    # Act
    await _run(user, "user@plante.org", otp, sender)

    # Assert
    assert sender.sent == [("user@plante.org", otp.codes[user.id])]


async def test_retry_reuses_the_active_code_instead_of_generating_a_new_one() -> None:
    # Arrange: a mesma task entregue de novo; o e-mail que chegar tem de ter o código aceito
    user = _unconfirmed()
    otp, sender = InMemoryOtpRepository(), RecordingEmailSender()
    otp.codes[user.id] = "PLA1234567"

    # Act
    await _run(user, "user@plante.org", otp, sender)

    # Assert
    assert sender.sent == [("user@plante.org", "PLA1234567")]


async def test_code_goes_to_the_pending_new_address() -> None:
    # Arrange
    user = make_user(email="atual@plante.org")
    user.request_email_change("novo@plante.org")
    otp, sender = InMemoryOtpRepository(), RecordingEmailSender()
    otp.codes[user.id] = "PLA1234567"

    # Act
    await _run(user, "novo@plante.org", otp, sender)

    # Assert
    assert sender.sent == [("novo@plante.org", "PLA1234567")]


async def test_late_task_for_an_address_the_account_moved_on_from_sends_nothing() -> None:
    # Arrange: asked for A, then for B (new code); A's task only runs now. The active code is B's
    # and would confirm B from A's inbox.
    user = make_user(email="atual@plante.org")
    user.request_email_change("b@plante.org")
    otp, sender = InMemoryOtpRepository(), RecordingEmailSender()
    otp.codes[user.id] = "PLA1234567"

    # Act
    await _run(user, "a@plante.org", otp, sender)

    # Assert
    assert sender.sent == []


async def test_late_task_after_the_account_was_verified_sends_nothing() -> None:
    # Arrange
    user = make_user(email="user@plante.org", is_verified=True)
    otp, sender = InMemoryOtpRepository(), RecordingEmailSender()

    # Act
    await _run(user, "user@plante.org", otp, sender)

    # Assert
    assert (sender.sent, otp.codes) == ([], {})


def test_task_is_acknowledged_only_after_running() -> None:
    # Act & Assert: worker encerrado no meio devolve a task para a fila (antes ela se perdia)
    assert (send_verification_email_task.acks_late, send_verification_email_task.reject_on_worker_lost) == (True, True)


def test_registration_is_routed_to_the_verification_email() -> None:
    # Arrange
    user_id = UserId(uuid4())

    # Act
    call = route_event(UserRegisteredEvent.create(user_id=user_id, email="new@plante.org", requires_verification=True))

    # Assert
    assert call == TaskCall(SEND_VERIFICATION_EMAIL_TASK, {"user_id": str(user_id), "email": "new@plante.org"})


def test_registration_without_verification_sends_no_email() -> None:
    # Act
    call = route_event(UserRegisteredEvent.create(user_id=UserId(uuid4()), email="new@plante.org", requires_verification=False))

    # Assert
    assert call is None


def test_code_request_is_routed_to_the_verification_email() -> None:
    # Arrange
    user_id = UserId(uuid4())

    # Act
    call = route_event(VerificationCodeRequestedEvent.create(user_id=user_id, email="novo@plante.org"))

    # Assert
    assert call == TaskCall(SEND_VERIFICATION_EMAIL_TASK, {"user_id": str(user_id), "email": "novo@plante.org"})


def test_other_events_are_not_routed() -> None:
    # Act
    call = route_event(DomainEvent(occurred_on=datetime.now(UTC)))

    # Assert
    assert call is None
