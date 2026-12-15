from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID, uuid4

import pytest

from src.modules.garden import PlantNotFoundError, UserPlant, UserPlantId
from src.modules.garden.tests.fakes import FakePlantLookup, make_user_plant
from src.modules.health.domain.use_cases.diagnose import (
    DiagnoseHealthInputDTO,
    DiagnoseHealthUseCase,
)
from src.modules.health.tests.fakes import (
    FakeHealthUnitOfWork,
    StubHealthAnalyzer,
    StubHealthEnricher,
    make_assessment,
)
from src.modules.identification import NotAPlantError
from src.modules.identity import TermsNotAcceptedError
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
from src.modules.training import DiseaseSuggestion, HealthSeverity
from src.modules.training.tests.fakes import FakeTrainingRecorder
from src.shared.domain import (
    ExternalServiceError,
    IImageSanitizer,
    InvalidImageError,
    UserId,
    UserNotFoundError,
)
from src.shared.tests.fakes import (
    LOCAL_DAY,
    FixedDayCalendar,
    MarkingSanitizer,
    RecordingImageStorage,
    RejectingSanitizer,
)

USER = UserId(UUID(int=1))


@dataclass
class _StaleWallet(FakeTokenWallet):
    """The early checks read the balance before another request spent it; only the charge sees it."""
    enrich: bool = False

    async def ensure_can_diagnose(self, user_id: UserId, now: datetime) -> None:
        return None

    async def can_enrich_diagnosis(self, user_id: UserId, now: datetime) -> bool:
        return self.enrich


@dataclass
class _Scenario:
    """O use case com todas as portas em memória, para o teste olhar o estado de cada uma."""
    health_probability: float = 0.1
    used_today: int = 0
    daily_limit: int = 30
    plant: UserPlant = field(default_factory=lambda: make_user_plant(user_id=USER))
    uow: FakeHealthUnitOfWork = field(default_factory=FakeHealthUnitOfWork)
    analyzer: StubHealthAnalyzer = field(init=False)
    enricher: StubHealthEnricher = field(default_factory=StubHealthEnricher)
    storage: RecordingImageStorage = field(default_factory=RecordingImageStorage)
    users: FakeUserDirectory = field(default_factory=FakeUserDirectory)
    wallet: FakeTokenWallet = field(init=False)
    budget: IProviderBudget = field(init=False)
    provider_calls: InMemoryUsageCounter = field(init=False)
    training: FakeTrainingRecorder = field(default_factory=FakeTrainingRecorder)
    sanitizer: IImageSanitizer = field(default_factory=MarkingSanitizer)

    def __post_init__(self) -> None:
        self.analyzer = StubHealthAnalyzer(make_assessment(self.health_probability))
        self.wallet = FakeTokenWallet(used_today=self.used_today)
        self.budget, self.provider_calls = make_provider_budget(self.daily_limit)

    def use_case(self) -> DiagnoseHealthUseCase:
        return DiagnoseHealthUseCase(
            uow=self.uow,
            sanitizer=self.sanitizer,
            health_analyzer=self.analyzer,
            enricher=self.enricher,
            storage=self.storage,
            users=self.users,
            wallet=self.wallet,
            budget=self.budget,
            training=self.training,
            plants=FakePlantLookup(self.plant),
            calendar=FixedDayCalendar(),
        )

    def dto(self, user_plant_id: UserPlantId | None = None) -> DiagnoseHealthInputDTO:
        return DiagnoseHealthInputDTO(
            user_id=USER,
            user_plant_id=user_plant_id or self.plant.id,
            image_bytes=b"img",
            latitude=-27.5954,
            longitude=-48.548,
        )


async def test_unhealthy_plant_gets_the_gemini_analysis_and_pays_the_extra_token() -> None:
    # Arrange
    scenario = _Scenario(health_probability=0.1)

    # Act
    output = await scenario.use_case().execute(scenario.dto())

    # Assert
    record = output.record
    assert (record.vitality_score, record.source, record.treatment_plan) == (0.5, "kindwise+gemini", ("water less",))
    assert record.severity == HealthSeverity.MODERATE
    assert scenario.enricher.requests == [("Monstera deliciosa", ["leaf_spots"])]
    assert [cost for _, cost in scenario.wallet.charges] == [FeatureCost.DIAGNOSIS, FeatureCost.DIAGNOSIS_ENRICHMENT]
    assert scenario.uow.health_records.by_id == {record.id: record}
    assert scenario.wallet.charged == 2


async def test_healthy_enough_plant_is_diagnosed_by_kindwise_alone() -> None:
    # Arrange: probabilidade de saúde a partir de 0.5 não aciona o Gemini
    scenario = _Scenario(health_probability=0.9)

    # Act
    output = await scenario.use_case().execute(scenario.dto())

    # Assert
    assert scenario.enricher.requests == []
    assert (output.record.vitality_score, output.record.source) == (0.9, "kindwise")
    assert output.record.is_healthy
    assert scenario.wallet.charged == 1


async def test_gemini_failure_degrades_to_kindwise_without_the_extra_token() -> None:
    # Arrange
    scenario = _Scenario()
    scenario.enricher.failure = ExternalServiceError(service="Gemini", retryable=True)

    # Act
    output = await scenario.use_case().execute(scenario.dto())

    # Assert
    record = output.record
    assert (record.vitality_score, record.treatment_plan, record.source) == (0.1, (), "kindwise")
    assert record.severity == HealthSeverity.CRITICAL
    assert scenario.wallet.charged == 1


async def test_extra_token_spent_meanwhile_leaves_the_diagnosis_kindwise_only() -> None:
    # Arrange: the add-on fit at the early check, but another request spent the last token
    scenario = _Scenario(used_today=1)
    scenario.wallet = _StaleWallet(used_today=2, enrich=True)

    # Act
    output = await scenario.use_case().execute(scenario.dto())

    # Assert
    assert (output.record.source, scenario.enricher.requests) == ("kindwise", [])
    assert scenario.wallet.charges == [(USER, FeatureCost.DIAGNOSIS)]


async def test_a_token_taken_meanwhile_stops_before_the_provider() -> None:
    # Arrange: another request spent the last token between this one's check and its charge
    scenario = _Scenario()
    scenario.wallet = _StaleWallet(used_today=3)

    # Act & Assert
    with pytest.raises(DailyQuotaExceededError):
        await scenario.use_case().execute(scenario.dto())
    assert (scenario.analyzer.received, scenario.provider_calls.total) == ([], 0)


async def test_provider_failure_gives_the_token_back() -> None:
    # Arrange
    scenario = _Scenario()
    scenario.analyzer.error = ExternalServiceError(service="Kindwise", retryable=True)

    # Act & Assert
    with pytest.raises(ExternalServiceError):
        await scenario.use_case().execute(scenario.dto())
    assert scenario.wallet.charged == 0
    assert scenario.training.is_empty


async def test_diagnosis_records_an_anonymous_training_sample_linked_one_way() -> None:
    # Arrange
    scenario = _Scenario()

    # Act
    output = await scenario.use_case().execute(scenario.dto())

    # Assert: o diagnóstico aponta para a amostra; a amostra não tem dono, nem a foto do usuário
    (sample,) = scenario.training.health_samples
    assert output.record.training_sample_id == sample.id
    assert output.record.user_id == USER
    assert sample.image_key == "training/identifications/1.jpg"
    assert sample.image_key != output.record.image_key
    assert sample.reference_image_keys == ("species/references/1.jpg",)
    assert scenario.storage.rehosted == ["https://kindwise.test/ref.jpg"]
    assert sample.signals.diseases == (DiseaseSuggestion("leaf_spots", 0.8),)
    assert (sample.location.country, sample.location.state) == ("BR", "SP")
    assert (sample.location.grid_latitude, sample.location.grid_longitude) == (-27.6, -48.5)
    assert sample.period == date(LOCAL_DAY.year, LOCAL_DAY.month, 1)  # the local month, not UTC's


async def test_only_the_sanitized_image_leaves_the_app() -> None:
    # Arrange
    scenario = _Scenario()

    # Act
    await scenario.use_case().execute(scenario.dto())

    # Assert
    assert scenario.analyzer.received == [b"clean:img"]
    assert scenario.storage.user_uploads == [b"clean:img"]
    assert scenario.storage.training_uploads == [b"clean:img"]


async def test_response_keeps_the_provider_reference_images() -> None:
    # Arrange
    scenario = _Scenario()

    # Act
    output = await scenario.use_case().execute(scenario.dto())

    # Assert
    assert output.similar_images_urls == ("https://kindwise.test/ref.jpg",)


async def test_reference_image_that_fails_to_download_is_left_out() -> None:
    # Arrange: a reference link that 404s must not cost the user the paid diagnosis
    scenario = _Scenario()
    scenario.storage.unreachable = frozenset({"https://kindwise.test/ref.jpg"})

    # Act
    output = await scenario.use_case().execute(scenario.dto())

    # Assert
    assert scenario.training.health_samples[0].reference_image_keys == ()
    assert scenario.uow.health_records.by_id == {output.record.id: output.record}


async def test_photo_that_is_not_a_plant_charges_the_paid_call() -> None:
    # Arrange: the provider answered (and billed); otherwise a user could drain the service's
    # daily limit for free
    scenario = _Scenario()
    scenario.analyzer.error = NotAPlantError()

    # Act & Assert
    with pytest.raises(NotAPlantError):
        await scenario.use_case().execute(scenario.dto())
    assert scenario.wallet.charges == [(USER, FeatureCost.DIAGNOSIS)]
    assert scenario.uow.health_records.by_id == {}
    assert scenario.training.is_empty


async def test_unreadable_photo_spends_none_of_the_service_daily_limit() -> None:
    # Arrange
    scenario = _Scenario(sanitizer=RejectingSanitizer())

    # Act & Assert
    with pytest.raises(InvalidImageError):
        await scenario.use_case().execute(scenario.dto())
    assert (scenario.provider_calls.total, scenario.wallet.charged) == (0, 0)
    assert scenario.analyzer.received == []


async def test_diagnosis_without_tokens_is_refused_before_calling_providers() -> None:
    # Arrange: antes o /diagnose não conferia o saldo e gastava créditos dos provedores
    scenario = _Scenario(used_today=3)

    # Act & Assert
    with pytest.raises(DailyQuotaExceededError):
        await scenario.use_case().execute(scenario.dto())
    assert (scenario.analyzer.received, scenario.enricher.requests, scenario.storage.user_uploads) == ([], [], [])
    assert scenario.training.is_empty
    assert scenario.provider_calls.total == 0  # the user's own check comes first


async def test_diagnosis_past_the_service_daily_limit_is_refused_before_calling_providers() -> None:
    # Arrange: the user still has tokens, but the whole service spent today's calls
    scenario = _Scenario(daily_limit=0)

    # Act & Assert
    with pytest.raises(ServiceDailyLimitError):
        await scenario.use_case().execute(scenario.dto())
    assert (scenario.analyzer.received, scenario.enricher.requests, scenario.storage.user_uploads) == ([], [], [])
    assert (scenario.training.is_empty, scenario.wallet.charged) == (True, 0)


async def test_diagnosis_without_the_terms_in_force_sends_the_photo_nowhere() -> None:
    # Arrange
    scenario = _Scenario()
    scenario.users.without_terms.add(USER)

    # Act & Assert
    with pytest.raises(TermsNotAcceptedError):
        await scenario.use_case().execute(scenario.dto())
    assert (scenario.analyzer.received, scenario.storage.user_uploads, scenario.provider_calls.total) == ([], [], 0)


async def test_last_token_buys_the_diagnosis_without_gemini() -> None:
    # Arrange: sobra 1 token; o complemento custaria mais 1
    scenario = _Scenario(used_today=2)

    # Act
    output = await scenario.use_case().execute(scenario.dto())

    # Assert
    assert scenario.enricher.requests == []
    assert output.record.source == "kindwise"
    assert scenario.wallet.used_today == 3


async def test_plant_of_another_user_is_not_found_and_costs_nothing() -> None:
    # Arrange
    scenario = _Scenario(plant=make_user_plant(user_id=UserId(uuid4())))

    # Act & Assert
    with pytest.raises(PlantNotFoundError):
        await scenario.use_case().execute(scenario.dto(user_plant_id=scenario.plant.id))
    assert scenario.analyzer.received == []
    assert scenario.wallet.charges == []


async def test_missing_account_is_not_found() -> None:
    # Arrange
    scenario = _Scenario()
    scenario.users.missing.add(USER)

    # Act & Assert
    with pytest.raises(UserNotFoundError):
        await scenario.use_case().execute(scenario.dto())
    assert scenario.analyzer.received == []
