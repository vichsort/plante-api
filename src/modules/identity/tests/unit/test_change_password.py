"""Password change: the notice email is best effort once the new password is saved."""
import smtplib

from structlog.testing import capture_logs

from src.modules.identity.domain.use_cases.change_password import (
    ChangePasswordInputDTO,
    ChangePasswordUseCase,
)
from src.modules.identity.tests.fakes import (
    FakeIdentityUnitOfWork,
    InMemoryUserRepository,
    PlainHasher,
    RecordingEmailSender,
    make_user,
)

PASSWORD = "Secret1password"
NEW_PASSWORD = "N3wSecret!password"


class _SmtpDownSender(RecordingEmailSender):
    async def send_password_changed_notice(self, to_email: str) -> None:
        raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")


async def test_password_changes_even_when_the_notice_cannot_be_sent() -> None:
    # Arrange
    user = make_user(password=PASSWORD)
    uow = FakeIdentityUnitOfWork(InMemoryUserRepository(user))
    use_case = ChangePasswordUseCase(uow=uow, hasher=PlainHasher(), email_sender=_SmtpDownSender())

    # Act
    with capture_logs() as logs:
        await use_case.execute(ChangePasswordInputDTO(
            user_id=user.id, current_password=PASSWORD, new_password=NEW_PASSWORD,
        ))

    # Assert: saved, and the failure is in the log instead of a 500
    assert uow.users.by_id[user.id].hashed_password == f"hashed:{NEW_PASSWORD}"
    assert uow.commits == 1
    assert [entry["event"] for entry in logs] == ["email.password_notice_failed"]
