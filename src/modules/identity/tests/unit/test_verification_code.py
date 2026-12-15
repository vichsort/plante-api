"""Verification codes: format, check digit and an unpredictable generator."""
import random

from src.modules.identity.domain.value_objects.verification_code import VerificationCode


def test_generated_codes_do_not_follow_the_random_module_state() -> None:
    # Arrange: `random` is a predictable generator; its seed must not decide the code
    random.seed(42)
    first = VerificationCode.generate()
    random.seed(42)

    # Act
    second = VerificationCode.generate()

    # Assert
    assert first != second
    assert VerificationCode(str(second)) == second
