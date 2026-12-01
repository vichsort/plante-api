from typing import Annotated
from uuid import UUID

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, File, Form, UploadFile

from src.modules.identification.api.schemas import (
    IdentificationFeedbackRequest,
    IdentifyPlantResponse,
)
from src.modules.identification.container import IdentificationContainer
from src.modules.identification.domain.use_cases.give_feedback import (
    GiveIdentificationFeedbackInputDTO,
    GiveIdentificationFeedbackUseCase,
)
from src.modules.identification.domain.use_cases.identify_plant import (
    IdentifyPlantInputDTO,
    IdentifyPlantUseCase,
)
from src.modules.identification.domain.value_objects.ids import IdentificationId
from src.shared.api import (
    ApiResponse,
    CurrentUserId,
    MessageResponse,
    error_responses,
    read_image,
)
from src.shared.domain import ImageTooLargeError, UnauthorizedError

router = APIRouter(prefix="/identify", tags=["identification"], responses=error_responses(UnauthorizedError))


@router.post(
    "",
    status_code=200,
    response_model=ApiResponse[IdentifyPlantResponse],
    responses=error_responses(ImageTooLargeError, *IdentifyPlantUseCase.raises),
)
@inject
async def identify_plant(
    image: Annotated[UploadFile, File()],
    use_case: Annotated[IdentifyPlantUseCase, Depends(Provide[IdentificationContainer.identify_plant_use_case])],
    user_id: CurrentUserId,
    latitude: Annotated[float | None, Form(ge=-90, le=90)] = None,
    longitude: Annotated[float | None, Form(ge=-180, le=180)] = None,
) -> ApiResponse[IdentifyPlantResponse]:
    output = await use_case.execute(IdentifyPlantInputDTO(
        user_id=user_id,
        image_bytes=await read_image(image),
        latitude=latitude,
        longitude=longitude,
    ))
    return ApiResponse.success(IdentifyPlantResponse.from_domain(output))


@router.post(
    "/{identification_id}/feedback",
    status_code=200,
    response_model=ApiResponse[MessageResponse],
    responses=error_responses(*GiveIdentificationFeedbackUseCase.raises),
)
@inject
async def give_identification_feedback(
    identification_id: UUID,
    body: IdentificationFeedbackRequest,
    use_case: Annotated[
        GiveIdentificationFeedbackUseCase,
        Depends(Provide[IdentificationContainer.give_feedback_use_case]),
    ],
    user_id: CurrentUserId,
) -> ApiResponse[MessageResponse]:
    """A identificação acertou, errou ou o usuário não sabe. Pode ser enviado a qualquer momento."""
    await use_case.execute(GiveIdentificationFeedbackInputDTO(
        user_id=user_id,
        identification_id=IdentificationId(identification_id),
        verdict=body.verdict,
        suggested_name=body.suggested_name,
    ))
    return ApiResponse.success(MessageResponse(message="Feedback recorded."))
