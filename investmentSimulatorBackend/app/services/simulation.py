import math

from app.schemas import (
    ComparisonScenarioResult,
    MonthlyBalance,
    RequiredContributionRequest,
    RequiredContributionResponse,
    ScheduledSimulationRequest,
    ScheduledSimulationResponse,
    SimulationComparisonRequest,
    SimulationComparisonResponse,
    SimulationRequest,
    SimulationResponse,
    TimeToTargetRequest,
    TimeToTargetResponse,
)


def calculate_simulation(request: SimulationRequest) -> SimulationResponse:
    """Calculate monthly balances using an effective annual return rate.

    Monthly contributions are added at the end of each month.
    """
    initial_amount = request.initial_amount or 0.0
    monthly_contribution = request.monthly_contribution or 0.0
    monthly_rate = (1 + request.annual_return_percent / 100) ** (1 / 12) - 1
    balance = initial_amount
    invested = initial_amount
    monthly_balances: list[MonthlyBalance] = []

    for month in range(1, request.years * 12 + 1):
        balance *= 1 + monthly_rate
        balance += monthly_contribution
        invested += monthly_contribution
        monthly_balances.append(
            MonthlyBalance(
                month=month,
                invested_amount=round(invested, 2),
                balance=round(balance, 2),
            )
        )

    final_balance = round(balance, 2)
    total_invested = round(invested, 2)

    return SimulationResponse(
        initial_amount=initial_amount,
        monthly_contribution=monthly_contribution,
        annual_return_percent=request.annual_return_percent,
        years=request.years,
        total_invested=total_invested,
        final_balance=final_balance,
        total_return=round(final_balance - total_invested, 2),
        monthly_balances=monthly_balances,
    )


def compare_simulations(
    request: SimulationComparisonRequest,
) -> SimulationComparisonResponse:
    """Calculate and summarize multiple investment scenarios."""
    results: list[ComparisonScenarioResult] = []

    for scenario in request.scenarios:
        result = calculate_simulation(scenario)
        results.append(
            ComparisonScenarioResult(
                name=scenario.name,
                initial_amount=result.initial_amount,
                monthly_contribution=result.monthly_contribution,
                annual_return_percent=result.annual_return_percent,
                years=result.years,
                total_invested=result.total_invested,
                final_balance=result.final_balance,
                total_return=result.total_return,
                monthly_balances=result.monthly_balances,
            )
        )

    return SimulationComparisonResponse(scenarios=results)


def calculate_scheduled_simulation(
    request: ScheduledSimulationRequest,
) -> ScheduledSimulationResponse:
    """Project a balance through consecutive phases with different contributions."""
    monthly_rate = (1 + request.annual_return_percent / 100) ** (1 / 12) - 1
    balance = request.initial_amount
    invested = request.initial_amount
    current_month = 0
    monthly_balances: list[MonthlyBalance] = []

    for phase in request.contribution_phases:
        for _ in range(phase.years * 12):
            current_month += 1
            balance *= 1 + monthly_rate
            balance += phase.monthly_contribution
            invested += phase.monthly_contribution
            monthly_balances.append(
                MonthlyBalance(
                    month=current_month,
                    invested_amount=round(invested, 2),
                    balance=round(balance, 2),
                )
            )

    final_balance = round(balance, 2)
    total_invested = round(invested, 2)
    return ScheduledSimulationResponse(
        initial_amount=request.initial_amount,
        annual_return_percent=request.annual_return_percent,
        years=sum(phase.years for phase in request.contribution_phases),
        contribution_phases=request.contribution_phases,
        total_invested=total_invested,
        final_balance=final_balance,
        total_return=round(final_balance - total_invested, 2),
        monthly_balances=monthly_balances,
    )


def calculate_required_monthly_contribution(
    request: RequiredContributionRequest,
) -> RequiredContributionResponse:
    """Calculate the monthly end-of-month contribution needed to reach a target."""
    if request.months is not None:
        months = request.months
        years: int | float = months / 12
    else:
        assert request.years is not None
        months = request.years * 12
        years = request.years
    monthly_rate = (1 + request.annual_return_percent / 100) ** (1 / 12) - 1
    growth_factor = (1 + monthly_rate) ** months
    initial_future_value = request.initial_amount * growth_factor
    remaining_target = request.target_amount - initial_future_value

    if remaining_target <= 0:
        monthly_contribution = 0.0
    elif abs(monthly_rate) < 1e-12:
        monthly_contribution = remaining_target / months
    else:
        annuity_factor = (growth_factor - 1) / monthly_rate
        monthly_contribution = remaining_target / annuity_factor

    # Round up to cents so rounding does not leave the projection below the target.
    monthly_contribution = math.ceil(monthly_contribution * 100 - 1e-9) / 100
    annuity_factor = (
        float(months)
        if abs(monthly_rate) < 1e-12
        else (growth_factor - 1) / monthly_rate
    )
    projected_balance = initial_future_value + monthly_contribution * annuity_factor
    total_invested = request.initial_amount + monthly_contribution * months
    projected_balance = round(projected_balance, 2)
    total_invested = round(total_invested, 2)

    return RequiredContributionResponse(
        target_amount=request.target_amount,
        initial_amount=request.initial_amount,
        annual_return_percent=request.annual_return_percent,
        years=years,
        months=months,
        monthly_contribution=monthly_contribution,
        total_invested=total_invested,
        projected_balance=projected_balance,
        total_return=round(projected_balance - total_invested, 2),
    )


def calculate_months_to_target(
    request: TimeToTargetRequest,
) -> TimeToTargetResponse | None:
    """Find the first month the balance reaches the target, up to 100 years."""
    initial_amount = request.initial_amount
    monthly_contribution = request.monthly_contribution
    balance = initial_amount
    invested = initial_amount
    monthly_rate = (1 + request.annual_return_percent / 100) ** (1 / 12) - 1
    monthly_balances: list[MonthlyBalance] = []

    if balance >= request.target_amount:
        months_to_target = 0
    else:
        months_to_target = 0
        for month in range(1, 100 * 12 + 1):
            balance *= 1 + monthly_rate
            balance += monthly_contribution
            invested += monthly_contribution
            monthly_balances.append(
                MonthlyBalance(
                    month=month,
                    invested_amount=round(invested, 2),
                    balance=round(balance, 2),
                )
            )
            if balance >= request.target_amount:
                months_to_target = month
                break

        if months_to_target == 0:
            return None

    final_balance = round(balance, 2)
    total_invested = round(invested, 2)
    return TimeToTargetResponse(
        target_amount=request.target_amount,
        initial_amount=initial_amount,
        monthly_contribution=monthly_contribution,
        annual_return_percent=request.annual_return_percent,
        months_to_target=months_to_target,
        total_invested=total_invested,
        final_balance=final_balance,
        total_return=round(final_balance - total_invested, 2),
        monthly_balances=monthly_balances,
    )
