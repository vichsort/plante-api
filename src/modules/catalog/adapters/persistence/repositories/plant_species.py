from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.catalog.adapters.persistence.mappers.plant_species import (
    PlantSpeciesMapper,
)
from src.modules.catalog.adapters.persistence.models.plant_species import (
    PlantSpeciesModel,
)
from src.modules.catalog.domain.entities.plant_species import (
    EnrichmentStatus,
    PlantSpecies,
)
from src.modules.catalog.domain.ports.species_repository import IPlantSpeciesRepository
from src.modules.catalog.domain.value_objects.ids import PlantSpeciesId
from src.shared.adapters import insert_values


class PlantSpeciesRepository(IPlantSpeciesRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, species: PlantSpecies) -> PlantSpecies:
        model = PlantSpeciesMapper.to_model(species)
        # merge: INSERT para entidade nova, UPDATE para existente (add sempre tentaria INSERT)
        model = await self._session.merge(model)
        await self._session.flush()
        return PlantSpeciesMapper.to_domain(model)

    async def add_if_absent(self, species: PlantSpecies) -> PlantSpecies:
        # Two identifications of a new species at once: the second waits for the first and keeps its row
        stmt = (
            insert(PlantSpeciesModel)
            .values(insert_values(PlantSpeciesMapper.to_model(species)))
            .on_conflict_do_nothing(index_elements=[PlantSpeciesModel.scientific_name])
        )
        await self._session.execute(stmt)
        registered = await self.get_by_scientific_name(species.scientific_name)
        if registered is None:
            raise LookupError(f"Species {species.scientific_name} was neither inserted nor found.")
        return registered

    async def get_by_id(self, species_id: PlantSpeciesId) -> PlantSpecies | None:
        stmt = select(PlantSpeciesModel).where(PlantSpeciesModel.id == species_id)
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return PlantSpeciesMapper.to_domain(model) if model else None

    async def get_by_scientific_name(self, scientific_name: str) -> PlantSpecies | None:
        stmt = select(PlantSpeciesModel).where(
            PlantSpeciesModel.scientific_name == scientific_name
        )
        result = await self._session.execute(stmt)
        model = result.scalar_one_or_none()
        return PlantSpeciesMapper.to_domain(model) if model else None

    async def update_enrichment_status(
        self,
        scientific_name: str,
        status: EnrichmentStatus,
    ) -> None:
        stmt = (
            update(PlantSpeciesModel)
            .where(PlantSpeciesModel.scientific_name == scientific_name)
            .values(enrichment_status=status)
        )
        if status == EnrichmentStatus.ENRICHED:
            stmt = stmt.values(enriched_at=datetime.now(UTC))
        await self._session.execute(stmt)

    async def list_pending_enrichment(self, limit: int = 50) -> list[PlantSpecies]:
        stmt = (
            select(PlantSpeciesModel)
            .where(PlantSpeciesModel.enrichment_status == EnrichmentStatus.PENDING.value)
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return [PlantSpeciesMapper.to_domain(m) for m in result.scalars().all()]