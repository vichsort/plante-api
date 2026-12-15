from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

import pytest

from src.modules.catalog import ImageSource
from src.modules.catalog.tests.fakes import FakeSpeciesRegistry
from src.modules.identification.domain.events import PlantIdentifiedEvent
from src.modules.identification.domain.exceptions import (
    LowConfidenceError,
    NotAPlantError,
)
from src.modules.identification.domain.ports.plant_identifier import SimilarImage
from src.modules.identification.domain.use_cases.identify_plant import (
    IdentifyPlantInputDTO,
    IdentifyPlantUseCase,
)
from src.modules.identification.tests.fakes import (
    FakeIdentificationUnitOfWork,
    StubPlantIdentifier,
    make_result,
)
from src.modules.identity import TermsNotAcceptedError, UserLocation
from src.modules.identity.tests.fakes import FakeUserDirectory
from src.modules.quota import (
    DailyQuotaExceededError,
    FeatureCost,
    IProviderBudget,
    ServiceDailyLimitError,
)
from src.modules.quota.tests.fakes import (
    FakeTokenWallet,
    InMemoryUsageCounter,
    make_provider_budget,
)
from src.modules.training.tests.fakes import FakeTrainingRecorder
from src.shared.domain import (
    ExternalServiceError,
    IImageSanitizer,
    InvalidImageError,
    UserId,
)
from src.shared.tests.fakes import (
    LOCAL_DAY,
    FixedDayCalendar,
    MarkingSanitizer,
    RecordingImageStorage,
    RecordingPublisher,
    RejectingSanitizer,
)

USER = UserId(UUID(int=1))


class _BrokenStorage(RecordingImageStorage):
    async def upload_identification_image(
        self, image_bytes: bytes, scientific_name: str, confidence_value: float, user_id: UserId,
    ) -> str:
        raise ExternalServiceError(service="S3", retryable=True)


class _StaleWallet(FakeTokenWallet):
    """The early check read the balance before another request spent it; only the charge sees it."""

    async def ensure_can_identify(self, user_id: UserId, now: datetime) -> None:
        return None


@dataclass
class _Scenario:
    """O use case com todas as portas em memória, para o teste olhar o estado de cada uma."""
    confidence: float = 0.9
    used_today: int = 0
    daily_limit: int = 30
    uow: FakeIdentificationUnitOfWork = field(default_factory=FakeIdentificationUnitOfWork)
    identifier: StubPlantIdentifier = field(init=False)
    storage: RecordingImageStorage = field(default_factory=RecordingImageStorage)
    publisher: RecordingPublisher = field(default_factory=RecordingPublisher)
    wallet: FakeTokenWallet = field(init=False)
    budget: IProviderBudget = field(init=False)
    provider_calls: InMemoryUsageCounter = field(init=False)
    training: FakeTrainingRecorder = field(default_factory=FakeTrainingRecorder)
    catalog: FakeSpeciesRegistry = field(default_factory=FakeSpeciesRegistry)
    location: UserLocation = field(default_factory=lambda: UserLocation(country="BR", state="SP"))
    terms_accepted: bool = True
    sanitizer: IImageSanitizer = field(default_factory=MarkingSanitizer)

    def __post_init__(self) -> None:
        self.identifier = StubPlantIdentifier(make_result(confidence=self.confidence))
        self.wallet = FakeTokenWallet(used_today=self.used_today)
        self.budget, self.provider_calls = make_provider_budget(self.daily_limit)

    def use_case(self) -> IdentifyPlantUseCase:
        return IdentifyPlantUseCase(
            uow=self.uow,
            sanitizer=self.sanitizer,
            plant_identifier=self.identifier,
            storage=self.storage,
            publisher=self.publisher,
            users=FakeUserDirectory(location=self.location, without_terms=set() if self.terms_accepted else {USER}),
            wallet=self.wallet,
            budget=self.budget,
            training=self.training,
            catalog=self.catalog,
            calendar=FixedDayCalendar(),
        )


async def test_records_identification_and_anonymous_training_sample() -> None:
    # Arrange
    scenario = _Scenario()
    dto = IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img", latitude=-23.5617, longitude=-46.6559)

    # Act
    output = await scenario.use_case().execute(dto)

    # Assert: lado do usuário com dono, foto dele e o vínculo de mão única para o treino
    (identification,) = scenario.uow.identifications.by_id.values()
    (sample,) = scenario.training.identification_samples
    assert output.identification_id == identification.id
    assert identification.user_id == USER
    assert identification.image_key == "identifications/1.jpg"
    assert identification.training_sample_id == sample.id
    # Treino: cópia própria da foto, sinais dos provedores, só o mês e GPS aproximado
    assert sample.image_key == "training/identifications/1.jpg"
    assert sample.signals == scenario.identifier.result.signals
    assert sample.period == date(LOCAL_DAY.year, LOCAL_DAY.month, 1)  # the local month, not UTC's
    assert (sample.location.grid_latitude, sample.location.grid_longitude) == (-23.6, -46.7)
    assert (sample.location.country, sample.location.state) == ("BR", "SP")


async def test_without_coordinates_training_keeps_only_the_state() -> None:
    # Arrange
    scenario = _Scenario()

    # Act
    await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img"))

    # Assert
    location = scenario.training.identification_samples[0].location
    assert (location.grid_latitude, location.grid_longitude) == (None, None)
    assert location.state == "SP"


async def test_providers_and_storage_only_receive_the_sanitized_photo() -> None:
    # Arrange
    scenario = _Scenario()

    # Act
    await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img"))

    # Assert
    assert [image for image, _, _ in scenario.identifier.calls] == [b"clean:img"]
    assert scenario.storage.user_uploads == [b"clean:img"]
    assert scenario.storage.training_uploads == [b"clean:img"]


async def test_writes_in_one_transaction_charges_one_token_and_publishes_after_commit() -> None:
    # Arrange
    scenario = _Scenario()

    # Act
    await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img"))

    # Assert: a short one reserves the token before the AI, another writes the result after it;
    # none stays open during the calls
    assert (scenario.uow.opened, scenario.uow.commits) == (2, 2)
    assert scenario.wallet.charges == [(USER, FeatureCost.IDENTIFY)]
    assert [type(event) for event in scenario.publisher.events] == [PlantIdentifiedEvent]


async def test_registers_the_species_in_the_catalog() -> None:
    # Arrange
    scenario = _Scenario()

    # Act
    await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img"))

    # Assert
    (identification,) = scenario.uow.identifications.by_id.values()
    assert scenario.catalog.species["Monstera deliciosa"].id == identification.species_id


async def test_identification_without_tokens_is_refused_before_calling_providers() -> None:
    # Arrange
    scenario = _Scenario(used_today=3)

    # Act & Assert
    with pytest.raises(DailyQuotaExceededError):
        await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img"))
    assert scenario.identifier.calls == []
    assert scenario.uow.commits == 0
    assert scenario.provider_calls.total == 0  # the user's own check comes first


async def test_identification_past_the_service_daily_limit_is_refused_before_calling_providers() -> None:
    # Arrange: the user still has tokens, but the whole service spent today's calls
    scenario = _Scenario(daily_limit=1)
    await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img"))

    # Act & Assert
    with pytest.raises(ServiceDailyLimitError):
        await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img"))
    assert len(scenario.identifier.calls) == 1
    assert scenario.wallet.charged == 1  # the refused one got its token back
    assert scenario.wallet.refunds == [(USER, FeatureCost.IDENTIFY)]


async def test_a_token_taken_meanwhile_stops_before_the_provider() -> None:
    # Arrange: another request spent the last token between this one's check and its charge
    scenario = _Scenario(used_today=3)
    scenario.wallet = _StaleWallet(used_today=3)

    # Act & Assert
    with pytest.raises(DailyQuotaExceededError):
        await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img"))
    assert (scenario.identifier.calls, scenario.provider_calls.total) == ([], 0)


async def test_provider_failure_gives_the_token_back() -> None:
    # Arrange: not the user's fault, and nothing was delivered
    scenario = _Scenario()
    scenario.identifier.error = ExternalServiceError(service="Kindwise", retryable=True)

    # Act & Assert
    with pytest.raises(ExternalServiceError):
        await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img"))
    assert scenario.wallet.charged == 0
    assert scenario.training.is_empty


async def test_storage_failure_gives_the_token_back() -> None:
    # Arrange: the provider answered, but the user gets nothing
    scenario = _Scenario(storage=_BrokenStorage())

    # Act & Assert
    with pytest.raises(ExternalServiceError):
        await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img"))
    assert scenario.wallet.charged == 0
    assert scenario.uow.identifications.by_id == {}


async def test_identification_without_the_terms_in_force_sends_the_photo_nowhere() -> None:
    # Arrange: the photo would go to the providers and the dataset, which the terms cover
    scenario = _Scenario(terms_accepted=False)

    # Act & Assert
    with pytest.raises(TermsNotAcceptedError):
        await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img"))
    assert (scenario.identifier.calls, scenario.storage.user_uploads, scenario.provider_calls.total) == ([], [], 0)


async def test_rejected_confidence_records_nothing_but_charges_the_paid_call() -> None:
    # Arrange
    scenario = _Scenario(confidence=0.3)

    # Act & Assert
    with pytest.raises(LowConfidenceError):
        await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img"))
    assert scenario.training.is_empty
    assert scenario.storage.user_uploads == []
    assert scenario.uow.identifications.by_id == {}
    assert (scenario.wallet.charges, scenario.uow.commits) == ([(USER, FeatureCost.IDENTIFY)], 1)


async def test_photo_that_is_not_a_plant_charges_the_paid_call() -> None:
    # Arrange: the provider answered (and billed); otherwise a user could drain the service's
    # daily limit for free with photos of walls
    scenario = _Scenario()
    scenario.identifier.error = NotAPlantError()

    # Act & Assert
    with pytest.raises(NotAPlantError):
        await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img"))
    assert (scenario.wallet.charges, scenario.uow.commits) == ([(USER, FeatureCost.IDENTIFY)], 1)
    assert scenario.provider_calls.total == 1
    assert scenario.training.is_empty


async def test_unreadable_photo_spends_none_of_the_service_daily_limit() -> None:
    # Arrange: an empty or broken file never reaches a provider
    scenario = _Scenario(sanitizer=RejectingSanitizer())

    # Act & Assert
    with pytest.raises(InvalidImageError):
        await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b""))
    assert (scenario.provider_calls.total, scenario.wallet.charged) == (0, 0)
    assert scenario.identifier.calls == []


async def test_similar_image_that_fails_to_download_is_left_out() -> None:
    # Arrange: a reference link that 404s must not cost the user the paid identification
    good, broken = "https://cdn.test/good.jpg", "https://cdn.test/broken.jpg"
    scenario = _Scenario()
    scenario.identifier.result = make_result(similar_images=(
        SimilarImage(url=broken, similarity=0.9, source=ImageSource.KINDWISE_SIMILAR),
        SimilarImage(url=good, similarity=0.8, source=ImageSource.KINDWISE_SIMILAR),
    ))
    scenario.storage.unreachable = frozenset({broken})

    # Act
    await scenario.use_case().execute(IdentifyPlantInputDTO(user_id=USER, image_bytes=b"img"))

    # Assert
    assert scenario.catalog.reference_images == [
        ("Monstera deliciosa", "species/references/1.jpg", ImageSource.KINDWISE_SIMILAR),
    ]
    assert len(scenario.uow.identifications.by_id) == 1
    assert scenario.wallet.charged == 1
