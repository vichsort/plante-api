import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import structlog

from src.modules.garden import IPlantLookup, PlantNotFoundError, UserPlantId
from src.modules.health.domain.entities.health_record import HealthRecord
from src.modules.health.domain.ports.health_analyzer import (
    HealthAssessmentResult,
    IHealthAnalyzer,
)
from src.modules.health.domain.ports.health_enricher import (
    HealthDiagnosisEnrichment,
    IHealthEnricher,
)
from src.modules.health.domain.ports.unit_of_work import IHealthUnitOfWork
from src.modules.health.domain.value_objects.ids import HealthRecordId
from src.modules.identification import NotAPlantError
from src.modules.identity import IUserDirectory, TermsNotAcceptedError, UserLocation
from src.modules.quota import (
    DailyQuotaExceededError,
    FeatureCost,
    IProviderBudget,
    ITokenWallet,
    ServiceDailyLimitError,
)
from src.modules.training import (
    HealthSeverity,
    HealthSource,
    ITrainingRecorder,
    TrainingHealthSample,
    TrainingLocation,
    month_of,
)
from src.shared.domain import (
    ExternalServiceError,
    IImageSanitizer,
    IImageStorage,
    InvalidImageError,
    LocalCalendar,
    UserId,
    UserNotFoundError,
)

log = structlog.stdlib.get_logger()

# Abaixo desta probabilidade de saúde o Gemini complementa o diagnóstico (se couber no saldo)
_UNHEALTHY_THRESHOLD = 0.5


def _map_severity(vitality: float) -> HealthSeverity:
    if vitality >= 0.85:
        return HealthSeverity.HEALTHY
    if vitality >= 0.65:
        return HealthSeverity.LOW
    if vitality >= 0.45:
        return HealthSeverity.MODERATE
    if vitality >= 0.25:
        return HealthSeverity.HIGH
    return HealthSeverity.CRITICAL

@dataclass(frozen=True)
class DiagnoseHealthInputDTO:
    user_id: UserId
    user_plant_id: UserPlantId
    image_bytes: bytes
    latitude: float | None = None
    longitude: float | None = None

@dataclass(frozen=True)
class DiagnoseHealthOutput:
    record: HealthRecord
    image_url: str  # signed link of the photo (expires)
    similar_images_urls: tuple[str, ...]


class DiagnoseHealthUseCase:
    """
    Diagnostica a foto e grava, sem ligação de volta entre eles, o **diagnóstico** (histórico do
    usuário) e a **amostra de treino de saúde** (anônima: cópia própria da foto, sinais do
    Kindwise, mês e localização aproximada). O feedback do usuário chega depois, a qualquer
    momento (`GiveHealthFeedbackUseCase`).
    """

    raises = (
        ExternalServiceError,
        InvalidImageError,
        NotAPlantError,
        PlantNotFoundError,
        DailyQuotaExceededError,
        ServiceDailyLimitError,
        TermsNotAcceptedError,
        UserNotFoundError,
    )

    def __init__(
        self,
        uow: IHealthUnitOfWork,
        sanitizer: IImageSanitizer,
        health_analyzer: IHealthAnalyzer,
        enricher: IHealthEnricher,
        storage: IImageStorage,
        users: IUserDirectory,
        wallet: ITokenWallet,
        budget: IProviderBudget,
        training: ITrainingRecorder,
        plants: IPlantLookup,
        calendar: LocalCalendar,
    ) -> None:
        self._plants = plants
        self._calendar = calendar
        self._training = training
        self._users = users
        self._wallet = wallet
        self._budget = budget
        self._uow = uow
        self._sanitizer = sanitizer
        self._health_analyzer = health_analyzer
        self._enricher = enricher
        self._storage = storage

    async def execute(self, dto: DiagnoseHealthInputDTO) -> DiagnoseHealthOutput:
        now = datetime.now(UTC)

        # 1. Leitura curta: a transação não fica aberta durante as chamadas à IA e ao S3
        async with self._uow:
            region = await self._users.region_of(dto.user_id)
            await self._users.ensure_accepted_terms(dto.user_id)

            user_plant = await self._plants.get_for_user(dto.user_plant_id, dto.user_id)

            await self._wallet.ensure_can_diagnose(dto.user_id, now)
            can_enrich = await self._wallet.can_enrich_diagnosis(dto.user_id, now)

        # 2. Só a foto já sem metadados (GPS, aparelho, data) sai daqui. Uma foto ilegível para no
        # sanitizer, antes de gastar token ou o teto diário do serviço
        image_bytes = await self._sanitizer.sanitize(dto.image_bytes)

        # 3. The token is reserved before the paid call, under the row lock: two simultaneous
        # requests cannot both spend the last one
        await self._charge(dto.user_id, FeatureCost.DIAGNOSIS, now)
        spent = [FeatureCost.DIAGNOSIS]
        try:
            await self._budget.take(now)
            assessment = await self._health_analyzer.assess_health(image_bytes)
        except (InvalidImageError, NotAPlantError):
            # The provider answered (and billed): the token stays spent even without a diagnosis
            raise
        except Exception:
            await self._refund(dto.user_id, spent, now)
            raise

        issues = [d.name for d in assessment.diseases]
        enrichment: HealthDiagnosisEnrichment | None = None
        if can_enrich and assessment.health_probability < _UNHEALTHY_THRESHOLD:
            enrichment = await self._enrich(dto.user_id, user_plant.scientific_name, issues, now)
            if enrichment:
                spent.append(FeatureCost.DIAGNOSIS_ENRICHMENT)

        # 4. Nothing delivered if storing fails: the tokens go back
        try:
            record, image_key = await self._record(dto, user_plant.scientific_name, assessment, enrichment, image_bytes, region, now)
        except Exception:
            await self._refund(dto.user_id, spent, now)
            raise

        return DiagnoseHealthOutput(
            record=record,
            image_url=await self._storage.signed_url(image_key),
            similar_images_urls=assessment.all_similar_images_urls,
        )

    async def _enrich(
        self, user_id: UserId, scientific_name: str, issues: list[str], now: datetime,
    ) -> HealthDiagnosisEnrichment | None:
        """
        The Gemini add-on, with its own token reserved first. It is complementary: no balance left
        (another request spent it meanwhile) or Gemini failing leaves the diagnosis Kindwise only,
        and a failure gives the extra token back.
        """
        try:
            await self._charge(user_id, FeatureCost.DIAGNOSIS_ENRICHMENT, now)
        except DailyQuotaExceededError:
            return None
        try:
            return await self._enricher.diagnose_health(scientific_name=scientific_name, issues=issues)
        except ExternalServiceError as exc:
            log.warning("diagnose.enrichment_unavailable", error=exc.message)
            await self._refund(user_id, [FeatureCost.DIAGNOSIS_ENRICHMENT], now)
            return None

    async def _record(
        self,
        dto: DiagnoseHealthInputDTO,
        scientific_name: str,
        assessment: HealthAssessmentResult,
        enrichment: HealthDiagnosisEnrichment | None,
        image_bytes: bytes,
        region: UserLocation,
        now: datetime,
    ) -> tuple[HealthRecord, str]:
        """Stores the photos and writes the training sample and the diagnosis in one transaction."""
        issues = tuple(d.name for d in assessment.diseases)
        vitality = enrichment.vitality_score if enrichment else assessment.health_probability
        severity = _map_severity(vitality)
        source: HealthSource = "kindwise+gemini" if enrichment else "kindwise"
        treatment_plan = enrichment.treatment_plan if enrichment else ()
        recovery_estimate_days = enrichment.recovery_estimate_days if enrichment else None
        notes = enrichment.notes if enrichment else None

        image_key = await self._storage.upload_identification_image(
            image_bytes=image_bytes,
            scientific_name=scientific_name,
            confidence_value=vitality,
            user_id=dto.user_id,
        )
        training_image_key = await self._storage.upload_training_image(
            image_bytes=image_bytes,
            scientific_name=scientific_name,
        )
        # Imagens de referência das doenças (do Kindwise, não do usuário) ficam com a amostra
        # Em paralelo; a que falhar fica de fora (é acessória, o diagnóstico já foi pago)
        rehosted = await asyncio.gather(*(
            self._storage.download_and_rehost(external_url=url, scientific_name=scientific_name)
            for url in assessment.all_similar_images_urls
        ))
        reference_keys = tuple(key for key in rehosted if key is not None)

        async with self._uow as uow:
            training_sample = TrainingHealthSample(
                id=TrainingHealthSample.new_id(),
                image_key=training_image_key,
                scientific_name=scientific_name,
                vitality_score=vitality,
                severity=severity,
                source=source,
                signals=assessment.signals,
                period=month_of(self._calendar.date_of(now)),
                location=TrainingLocation.coarse(region.country, region.state, dto.latitude, dto.longitude),
                issues_detected=issues,
                treatment_plan=treatment_plan,
                reference_image_keys=reference_keys,
                recovery_estimate_days=recovery_estimate_days,
                notes=notes,
            )
            await self._training.record_health_sample(training_sample)

            record = await uow.health_records.save(HealthRecord(
                id=HealthRecordId(uuid4()),
                user_plant_id=dto.user_plant_id,
                user_id=dto.user_id,
                scientific_name=scientific_name,
                diagnosed_at=now,
                vitality_score=vitality,
                severity=severity,
                source=source,
                image_key=image_key,
                training_sample_id=training_sample.id,
                issues_detected=issues,
                treatment_plan=treatment_plan,
                recovery_estimate_days=recovery_estimate_days,
                notes=notes,
            ))
            await uow.commit()
        return record, image_key

    async def _charge(self, user_id: UserId, cost: FeatureCost, now: datetime) -> None:
        async with self._uow as uow:
            await self._wallet.charge(user_id, cost, now)
            await uow.commit()

    async def _refund(self, user_id: UserId, costs: list[FeatureCost], charged_at: datetime) -> None:
        """Gives reserved tokens back; a failure here is logged, never hides the original error."""
        try:
            async with self._uow as uow:
                for cost in costs:
                    await self._wallet.refund(user_id, cost, charged_at)
                await uow.commit()
        except Exception as exc:
            log.error("quota.refund_failed", user_id=str(user_id), error=type(exc).__name__)
