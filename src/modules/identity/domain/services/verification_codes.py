from src.modules.identity.domain.ports.otp_repository import IOtpRepository
from src.modules.identity.domain.value_objects.verification_code import VerificationCode
from src.shared.domain import UserId

CODE_TTL_MINUTES = 15
# One code email per account per minute (resend and email change share it): no route may become a
# way to flood an address or spend the email provider's quota
CODE_EMAIL_COOLDOWN_SECONDS = 60
# Guesses allowed at one code; then it is discarded and a new one has to be requested (one email a
# minute), so a million possible codes cannot be walked through within the code's 15 minutes
MAX_CODE_ATTEMPTS = 5


async def code_to_send(otp_repo: IOtpRepository, user_id: UserId) -> str:
    """
    The code to email: the active one if there is one, so every email that arrives carries the
    accepted code (a task retry, a resend); a new one only after it expired.
    """
    raw_code = await otp_repo.get_active_code_for_user(user_id)
    if raw_code is None:
        raw_code = VerificationCode.generate().raw_code
        await otp_repo.save_code(user_id=user_id, code=raw_code, expires_in_minutes=CODE_TTL_MINUTES)
    return raw_code
