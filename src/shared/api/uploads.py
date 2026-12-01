from fastapi import UploadFile

from src.shared.domain.exceptions import ImageTooLargeError

# Phone photos stay well below (a 48 MP HEIC is ~5-10 MB); the sanitizer caps the pixels after this
MAX_IMAGE_BYTES = 15 * 1024 * 1024


async def read_image(upload: UploadFile) -> bytes:
    """
    The uploaded photo, or `ImageTooLargeError` (413) past `MAX_IMAGE_BYTES`. The declared size is
    checked first, and the read stops one byte past the cap, so a huge file never lands in memory.
    The body itself is capped by the reverse proxy (Starlette spools it to disk before the route).
    """
    if upload.size is not None and upload.size > MAX_IMAGE_BYTES:
        raise ImageTooLargeError(MAX_IMAGE_BYTES)
    data = await upload.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise ImageTooLargeError(MAX_IMAGE_BYTES)
    return data
