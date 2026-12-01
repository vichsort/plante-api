"""The photo upload cap: past it, a 413 before the bytes are loaded or decoded."""
import io

import pytest
from starlette.datastructures import UploadFile

from src.shared.api import MAX_IMAGE_BYTES, read_image
from src.shared.domain import ImageTooLargeError


def _upload(size: int, declared: bool = True) -> UploadFile:
    return UploadFile(file=io.BytesIO(b"x" * size), size=size if declared else None)


async def test_a_photo_up_to_the_cap_is_read_whole() -> None:
    # Act
    data = await read_image(_upload(MAX_IMAGE_BYTES))

    # Assert
    assert len(data) == MAX_IMAGE_BYTES


@pytest.mark.parametrize("declared", [True, False])
async def test_a_photo_over_the_cap_is_refused(declared: bool) -> None:
    # Arrange: with or without a declared size, the read stops one byte past the cap
    upload = _upload(MAX_IMAGE_BYTES + 1, declared=declared)

    # Act & Assert
    with pytest.raises(ImageTooLargeError) as error:
        await read_image(upload)
    assert error.value.details == {"max_bytes": MAX_IMAGE_BYTES}
