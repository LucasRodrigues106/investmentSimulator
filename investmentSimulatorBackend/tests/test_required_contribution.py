from app.schemas import RequiredContributionRequest
from app.schemas import TimeToTargetRequest
from app.services.simulation import (
    calculate_months_to_target,
    calculate_required_monthly_contribution,
)


def test_required_contribution_without_returns_rounds_up_to_reach_target() -> None:
    result = calculate_required_monthly_contribution(
        RequiredContributionRequest(
            target_amount=1_000_000,
            annual_return_percent=0,
            years=10,
        )
    )

    assert result.monthly_contribution == 8333.34
    assert result.projected_balance >= result.target_amount


def test_no_monthly_contribution_needed_when_initial_amount_reaches_target() -> None:
    result = calculate_required_monthly_contribution(
        RequiredContributionRequest(
            target_amount=100_000,
            initial_amount=100_000,
            annual_return_percent=0,
            years=10,
        )
    )

    assert result.monthly_contribution == 0
    assert result.projected_balance == 100_000


def test_positive_return_reaches_target() -> None:
    result = calculate_required_monthly_contribution(
        RequiredContributionRequest(
            target_amount=1_000_000,
            annual_return_percent=12,
            years=10,
        )
    )

    assert result.monthly_contribution > 0
    assert result.projected_balance >= result.target_amount


def test_required_contribution_accepts_months_with_zero_defaults() -> None:
    result = calculate_required_monthly_contribution(
        RequiredContributionRequest(
            target_amount=10_000,
            months=6,
        )
    )

    assert result.initial_amount == 0
    assert result.annual_return_percent == 0
    assert result.months == 6
    assert result.years == 0.5
    assert result.monthly_contribution == 1_666.67
    assert result.projected_balance >= result.target_amount


def test_months_to_target_defaults_to_zero_return() -> None:
    result = calculate_months_to_target(
        TimeToTargetRequest(
            target_amount=10_000,
            monthly_contribution=200,
        )
    )

    assert result is not None
    assert result.annual_return_percent == 0
    assert result.months_to_target == 50
    assert result.final_balance == 10_000


def test_months_to_target_returns_zero_when_initial_amount_reaches_goal() -> None:
    result = calculate_months_to_target(
        TimeToTargetRequest(
            target_amount=10_000,
            initial_amount=12_000,
        )
    )

    assert result is not None
    assert result.months_to_target == 0
    assert result.final_balance == 12_000
    assert result.monthly_balances == []


def test_months_to_target_returns_none_if_goal_is_not_reached() -> None:
    result = calculate_months_to_target(
        TimeToTargetRequest(
            target_amount=10_000,
        )
    )

    assert result is None
