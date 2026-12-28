from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_check() -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_required_contribution_endpoint_accepts_months_and_zero_defaults() -> None:
    response = client.post(
        "/api/simulations/required-contribution",
        json={"target_amount": 10_000, "months": 6},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["initial_amount"] == 0
    assert body["annual_return_percent"] == 0
    assert body["months"] == 6
    assert body["years"] == 0.5
    assert body["monthly_contribution"] == 1_666.67
    assert body["projected_balance"] >= body["target_amount"]


def test_required_contribution_endpoint_requires_exactly_one_period_unit() -> None:
    for request_body in (
        {"target_amount": 10_000},
        {"target_amount": 10_000, "years": 1, "months": 12},
    ):
        response = client.post(
            "/api/simulations/required-contribution",
            json=request_body,
        )
        assert response.status_code == 422


def test_required_contribution_endpoint_keeps_years_input_compatible() -> None:
    response = client.post(
        "/api/simulations/required-contribution",
        json={"target_amount": 10_000, "years": 1},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["years"] == 1
    assert body["months"] == 12
    assert body["monthly_contribution"] == 833.34


def test_simulation_without_returns() -> None:
    response = client.post(
        "/api/simulations",
        json={
            "initial_amount": 1000,
            "monthly_contribution": 100,
            "annual_return_percent": 0,
            "years": 1,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total_invested"] == 2200
    assert body["final_balance"] == 2200
    assert body["total_return"] == 0
    assert len(body["monthly_balances"]) == 12


def test_simulation_rejects_invalid_input() -> None:
    response = client.post(
        "/api/simulations",
        json={
            "initial_amount": -1,
            "monthly_contribution": 100,
            "annual_return_percent": 5,
            "years": 1,
        },
    )

    assert response.status_code == 422


def test_simulation_accepts_only_initial_amount() -> None:
    response = client.post(
        "/api/simulations",
        json={
            "initial_amount": 1000,
            "annual_return_percent": 0,
            "years": 1,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["initial_amount"] == 1000
    assert body["monthly_contribution"] == 0
    assert body["final_balance"] == 1000


def test_simulation_accepts_only_monthly_contribution_and_blank_initial_amount() -> None:
    response = client.post(
        "/api/simulations",
        json={
            "initial_amount": "",
            "monthly_contribution": 100,
            "annual_return_percent": 0,
            "years": 1,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["initial_amount"] == 0
    assert body["monthly_contribution"] == 100
    assert body["final_balance"] == 1200


def test_simulation_defaults_unspecified_amounts_and_rate_to_zero() -> None:
    response = client.post(
        "/api/simulations",
        json={
            "years": 1,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["initial_amount"] == 0
    assert body["monthly_contribution"] == 0
    assert body["annual_return_percent"] == 0
    assert body["final_balance"] == 0


def test_comparison_endpoint_returns_both_scenarios() -> None:
    response = client.post(
        "/api/simulations/compare",
        json={
            "scenarios": [
                {
                    "name": "Aportes mensais",
                    "monthly_contribution": 100,
                    "annual_return_percent": 0,
                    "years": 1,
                },
                {
                    "name": "Aporte inicial",
                    "initial_amount": 1000,
                    "annual_return_percent": 0,
                    "years": 1,
                },
            ]
        },
    )

    assert response.status_code == 200
    scenarios = response.json()["scenarios"]
    assert len(scenarios) == 2
    assert scenarios[0]["name"] == "Aportes mensais"
    assert scenarios[0]["final_balance"] == 1200
    assert len(scenarios[0]["monthly_balances"]) == 12
    assert scenarios[0]["monthly_balances"][0] == {
        "month": 1,
        "invested_amount": 100,
        "balance": 100,
    }
    assert scenarios[1]["name"] == "Aporte inicial"
    assert scenarios[1]["final_balance"] == 1000
    assert len(scenarios[1]["monthly_balances"]) == 12


def test_comparison_endpoint_accepts_more_than_two_scenarios() -> None:
    response = client.post(
        "/api/simulations/compare",
        json={
            "scenarios": [
                {
                    "name": f"Cenário {rate}%",
                    "monthly_contribution": 100,
                    "annual_return_percent": rate,
                    "years": 1,
                }
                for rate in (5, 8, 12)
            ]
        },
    )

    assert response.status_code == 200
    scenarios = response.json()["scenarios"]
    assert len(scenarios) == 3
    assert [scenario["annual_return_percent"] for scenario in scenarios] == [
        5,
        8,
        12,
    ]


def test_time_to_target_endpoint_with_zero_return() -> None:
    response = client.post(
        "/api/simulations/time-to-target",
        json={
            "target_amount": 10_000,
            "monthly_contribution": 200,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["annual_return_percent"] == 0
    assert body["months_to_target"] == 50
    assert body["final_balance"] == 10_000
    assert body["total_invested"] == 10_000
    assert len(body["monthly_balances"]) == 50


def test_time_to_target_endpoint_rejects_unreachable_goal() -> None:
    response = client.post(
        "/api/simulations/time-to-target",
        json={"target_amount": 10_000},
    )

    assert response.status_code == 422
