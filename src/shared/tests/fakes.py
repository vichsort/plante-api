"""Dublês das portas do kernel (sanitizer, armazenamento, eventos) para os testes de quem as usa."""
from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo

from src.shared.domain import (
    DomainEvent,
    IDomainPublisher,
    IImageSanitizer,
    IImageStorage,
    InvalidImageError,
    LocalCalendar,
    UserId,
)

# A local day UTC never is on the day the tests run: the last day of a month, years ago
LOCAL_DAY = date(2020, 1, 31)


@dataclass(frozen=True)
class FixedDayCalendar(LocalCalendar):
    """Answers `LOCAL_DAY` for any instant: shows a use case dates by the calendar, not by UTC."""
    timezone: ZoneInfo = field(default_factory=lambda: ZoneInfo("America/Sao_Paulo"))

    def date_of(self, instant: datetime) -> date:
        return LOCAL_DAY


class MarkingSanitizer(IImageSanitizer):
    """Prefixa os bytes: o teste confere que provedores e armazenamento só recebem a imagem limpa."""

    async def sanitize(self, image_bytes: bytes) -> bytes:
        return b"clean:" + image_bytes


class RejectingSanitizer(IImageSanitizer):
    """Refuses every photo, like the real one with an empty or unreadable file."""

    async def sanitize(self, image_bytes: bytes) -> bytes:
        raise InvalidImageError("Unreadable image.")


@dataclass
class RecordingImageStorage(IImageStorage):
    """Guarda os bytes de cada envio e devolve chaves previsíveis, no formato das reais."""
    user_uploads: list[bytes] = field(default_factory=list)
    training_uploads: list[bytes] = field(default_factory=list)
    rehosted: list[str] = field(default_factory=list)
    deleted_users: list[UserId] = field(default_factory=list)
    # External links that "fail to download": rehosting them gives no key
    unreachable: frozenset[str] = frozenset()

    async def upload_identification_image(
        self, image_bytes: bytes, scientific_name: str, confidence_value: float, user_id: UserId,
    ) -> str:
        self.user_uploads.append(image_bytes)
        return f"identifications/{len(self.user_uploads)}.jpg"

    async def download_and_rehost(self, external_url: str, scientific_name: str) -> str | None:
        if external_url in self.unreachable:
            return None
        self.rehosted.append(external_url)
        return f"species/references/{len(self.rehosted)}.jpg"

    async def delete_user_images(self, user_id: UserId) -> int:
        self.deleted_users.append(user_id)
        return 0

    async def upload_training_image(self, image_bytes: bytes, scientific_name: str) -> str:
        self.training_uploads.append(image_bytes)
        return f"training/identifications/{len(self.training_uploads)}.jpg"

    async def signed_url(self, key: str) -> str:
        return signed_link(key)


def signed_link(key: str) -> str:
    """The link the doubles sign for a key: tests compare the response with it."""
    return f"https://images.test/{key}?sig=fake"


@dataclass
class RecordingPublisher(IDomainPublisher):
    events: list[DomainEvent] = field(default_factory=list)

    async def publish(self, event: DomainEvent) -> None:
        self.events.append(event)
