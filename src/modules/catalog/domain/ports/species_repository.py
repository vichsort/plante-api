from abc import ABC, abstractmethod

from src.modules.catalog.domain.entities.plant_species import (
    EnrichmentStatus,
    PlantSpecies,
)
from src.modules.catalog.domain.value_objects.ids import PlantSpeciesId


class IPlantSpeciesRepository(ABC):
    @abstractmethod
    async def save(self, species: PlantSpecies) -> PlantSpecies:
        ...

    @abstractmethod
    async def add_if_absent(self, species: PlantSpecies) -> PlantSpecies:
        """Inserts the species, or returns the one with the same scientific name (even if registered concurrently)."""
        ...

    @abstractmethod
    async def get_by_id(self, species_id: PlantSpeciesId) -> PlantSpecies | None:
        ...

    @abstractmethod
    async def get_by_scientific_name(self, scientific_name: str) -> PlantSpecies | None:
        ...

    @abstractmethod
    async def update_enrichment_status(
        self,
        scientific_name: str,
        status: EnrichmentStatus,
    ) -> None:
        ...

    @abstractmethod
    async def list_pending_enrichment(self, limit: int = 50) -> list[PlantSpecies]:
        ...