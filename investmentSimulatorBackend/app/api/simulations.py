from fastapi import APIRouter, HTTPException

from app.schemas import (
    RequiredContributionRequest,
    RequiredContributionResponse,
    SimulationComparisonRequest,
    SimulationComparisonResponse,
    SimulationRequest,
    SimulationResponse,
    TimeToTargetRequest,
    TimeToTargetResponse,
)
from app.services.simulation import (
    calculate_months_to_target,
    calculate_required_monthly_contribution,
    calculate_simulation,
    compare_simulations,
)

router = APIRouter()


@router.post("/api/simulations", response_model=SimulationResponse)
def create_simulation(request: SimulationRequest) -> SimulationResponse:
    return calculate_simulation(request)


@router.post(
    "/api/simulations/required-contribution",
    response_model=RequiredContributionResponse,
)
def create_required_contribution(
    request: RequiredContributionRequest,
) -> RequiredContributionResponse:
    return calculate_required_monthly_contribution(request)


@router.post(
    "/api/simulations/time-to-target",
    response_model=TimeToTargetResponse,
)
def create_time_to_target(
    request: TimeToTargetRequest,
) -> TimeToTargetResponse:
    result = calculate_months_to_target(request)
    if result is None:
        raise HTTPException(
            status_code=422,
            detail="A meta não é alcançada em até 100 anos com os valores informados.",
        )
    return result


@router.post(
    "/api/simulations/compare",
    response_model=SimulationComparisonResponse,
)
def create_simulation_comparison(
    request: SimulationComparisonRequest,
) -> SimulationComparisonResponse:
    return compare_simulations(request)
