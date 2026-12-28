import json
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from app.main import app

client = TestClient(app)


def mocked_groq_response(
    monkeypatch,
    response_content: dict[str, object],
    follow_up_content: str | None = None,
) -> Mock:
    intent = str(response_content["intent"])
    arguments = {
        key: value for key, value in response_content.items() if key != "intent"
    }
    tool_call = SimpleNamespace(
        id="call_test",
        type="function",
        function=SimpleNamespace(
            name=intent,
            arguments=json.dumps(arguments),
        ),
    )
    completion = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=None, tool_calls=[tool_call])
            )
        ]
    )
    groq_client = Mock()
    groq_client.chat.completions.create.return_value = completion
    if follow_up_content is not None:
        follow_up = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=follow_up_content)
                )
            ]
        )
        groq_client.chat.completions.create.side_effect = [completion, follow_up]
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr("app.api.chat.Groq", lambda api_key: groq_client)
    return groq_client


def test_chat_refuses_requests_outside_investment_simulation_scope(monkeypatch) -> None:
    routing = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=(
                        'Claro! Use console.log("Olá, mundo") para imprimir no console.'
                    ),
                    tool_calls=[],
                )
            )
        ]
    )
    groq_client = Mock()
    groq_client.chat.completions.create.return_value = routing
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr("app.api.chat.Groq", lambda api_key: groq_client)

    response = client.post(
        "/api/chat",
        json={
            "messages": [
                {
                    "role": "user",
                    "content": 'Me escreva um código JS com console.log("olá mundo").',
                }
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "answered"
    assert "apenas com simulações de investimentos" in body["reply"]
    assert "console.log" not in body["reply"]
    assert "simulation" not in body
    assert groq_client.chat.completions.create.call_count == 1


def test_chat_routes_goal_question_to_required_contribution(monkeypatch) -> None:
    groq_client = mocked_groq_response(
        monkeypatch,
        {
            "intent": "required_contribution",
            "initial_amount": None,
            "monthly_contribution": None,
            "annual_return_percent": 12,
            "years": 10,
            "target_amount": 1_000_000,
        },
    )

    response = client.post(
        "/api/chat",
        json={
            "messages": [
                {
                    "role": "user",
                    "content": "Quanto preciso investir para chegar a R$ 1 milhão em 10 anos?",
                }
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "calculated"
    assert body["intent"] == "required_contribution"
    assert body["simulation"]["monthly_contribution"] > 0
    assert body["simulation"]["projected_balance"] >= 1_000_000
    assert "Meta:" in body["reply"]
    assert "Rentabilidade efetiva:" in body["reply"]
    assert "Prazo: 10 anos" in body["reply"]
    assert groq_client.chat.completions.create.call_count == 2
    routing_call = groq_client.chat.completions.create.call_args_list[0].kwargs
    assert routing_call["tool_choice"] == "auto"
    assert {
        tool["function"]["name"] for tool in routing_call["tools"]
    } == {
        "simulate_balance",
        "required_contribution",
        "time_to_target",
        "compare_scenarios",
    }
    final_call_messages = (
        groq_client.chat.completions.create.call_args_list[1].kwargs["messages"]
    )
    assert final_call_messages[-1]["role"] == "tool"
    assert final_call_messages[-2]["role"] == "assistant"


def test_chat_asks_only_for_period_then_calculates_six_months_with_zero_defaults(
    monkeypatch,
) -> None:
    def tool_completion(arguments: dict[str, object]) -> SimpleNamespace:
        tool_call = SimpleNamespace(
            id="call_test",
            type="function",
            function=SimpleNamespace(
                name="required_contribution",
                arguments=json.dumps(arguments),
            ),
        )
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=None, tool_calls=[tool_call])
                )
            ]
        )

    def text_completion(content: str) -> SimpleNamespace:
        return SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content=content))
            ]
        )

    groq_client = Mock()
    groq_client.chat.completions.create.side_effect = [
        tool_completion({"target_amount": 10_000}),
        text_completion("Qual prazo você deseja usar?"),
        text_completion("Qual prazo você deseja usar?"),
    ]
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr("app.api.chat.Groq", lambda api_key: groq_client)

    first_messages = [
        {
            "role": "user",
            "content": "Quanto eu precisaria guardar por mês para ter R$ 10 mil?",
        }
    ]
    first_response = client.post(
        "/api/chat",
        json={"messages": first_messages},
    )

    assert first_response.status_code == 200
    first_body = first_response.json()
    assert first_body["status"] == "needs_info"
    assert first_body["missing_fields"] == ["period"]
    clarification_prompt = (
        groq_client.chat.completions.create.call_args_list[1].kwargs["messages"][0][
            "content"
        ]
    )
    assert "Não peça valores opcionais" in clarification_prompt

    groq_client.chat.completions.create.side_effect = [
        tool_completion({"target_amount": 10_000, "months": 6}),
        text_completion(
            "Com aporte inicial de R$ 0 e rentabilidade de 0%, "
            "o aporte será R$ 1.666,67 por mês durante 6 meses."
        ),
    ]
    follow_up_messages = [
        *first_messages,
        {"role": "assistant", "content": first_body["reply"]},
        {"role": "user", "content": "6 meses"},
    ]
    second_response = client.post(
        "/api/chat",
        json={"messages": follow_up_messages},
    )

    assert second_response.status_code == 200
    second_body = second_response.json()
    assert second_body["status"] == "calculated"
    assert second_body["simulation"]["target_amount"] == 10_000
    assert second_body["simulation"]["initial_amount"] == 0
    assert second_body["simulation"]["annual_return_percent"] == 0
    assert second_body["simulation"]["months"] == 6
    assert second_body["simulation"]["monthly_contribution"] == 1_666.67
    assert "**Aporte mensal necessário:** R$ 1.666,67." in second_body["reply"]


def test_chat_defaults_missing_return_rate_to_zero(monkeypatch) -> None:
    groq_client = mocked_groq_response(
        monkeypatch,
        {
            "intent": "required_contribution",
            "initial_amount": None,
            "monthly_contribution": None,
            "annual_return_percent": None,
            "years": 10,
            "target_amount": 1_000_000,
        },
        follow_up_content=(
            "Para calcular, informe uma taxa anual. Posso considerar 8%?"
        ),
    )

    response = client.post(
        "/api/chat",
        json={
            "messages": [
                {
                    "role": "user",
                    "content": "Quanto preciso investir por mês para chegar a R$ 1 milhão em 10 anos?",
                }
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "calculated"
    assert body["simulation"]["annual_return_percent"] == 0
    assert body["simulation"]["monthly_contribution"] == 8333.34
    assert "considerei 0% ao ano" in body["reply"]
    assert "informe uma taxa anual" not in body["reply"]
    assert "8% ao ano" not in body["reply"]
    assert body["simulation"]["total_invested"] == 1_000_000.8
    assert body["simulation"]["projected_balance"] == 1_000_000.8
    assert groq_client.chat.completions.create.call_count == 1


def test_chat_projects_each_contribution_phase_for_its_full_duration(monkeypatch) -> None:
    groq_client = mocked_groq_response(
        monkeypatch,
        {
            "intent": "simulate_balance",
            "contribution_phases": [
                {"years": 5, "monthly_contribution": 200},
                {"years": 15, "monthly_contribution": 400},
            ],
        },
        follow_up_content=(
            "Considerando rentabilidade de 0%, você terá R$ 84.000 ao fim "
            "dos 20 anos."
        ),
    )

    response = client.post(
        "/api/chat",
        json={
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Vou investir 200 por mês por 5 anos e depois 400 por mês "
                        "por mais 15 anos. Quanto terei?"
                    ),
                }
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    simulation = body["simulation"]
    assert body["status"] == "calculated"
    assert simulation["years"] == 20
    assert simulation["annual_return_percent"] == 0
    assert simulation["total_invested"] == 84_000
    assert simulation["final_balance"] == 84_000
    assert len(simulation["monthly_balances"]) == 240
    assert simulation["monthly_balances"][59]["invested_amount"] == 12_000
    assert simulation["monthly_balances"][60]["invested_amount"] == 12_400
    assert "20 anos" in body["reply"]

    tool_parameters = (
        groq_client.chat.completions.create.call_args_list[0].kwargs["tools"]
    )
    simulate_tool = next(
        tool["function"]
        for tool in tool_parameters
        if tool["function"]["name"] == "simulate_balance"
    )
    assert "contribution_phases" in simulate_tool["parameters"]["properties"]


def test_chat_uses_illustrative_rate_after_user_confirms(monkeypatch) -> None:
    mocked_groq_response(
        monkeypatch,
        {
            "intent": "simulate_balance",
            "initial_amount": 1000,
            "monthly_contribution": 100,
            "annual_return_percent": 8,
            "years": 5,
        },
    )

    response = client.post(
        "/api/chat",
        json={
            "messages": [
                {
                    "role": "user",
                    "content": "Simule R$ 1.000 iniciais e R$ 100 mensais por 5 anos.",
                },
                {
                    "role": "assistant",
                    "content": (
                        "A taxa anual não foi informada. Posso usar 8% ao ano como "
                        "hipótese ilustrativa? Responda sim para confirmar."
                    ),
                },
                {"role": "user", "content": "Sim, pode usar."},
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "calculated"
    assert body["simulation"]["annual_return_percent"] == 8


def test_chat_converts_monthly_return_to_effective_annual_rate(monkeypatch) -> None:
    mocked_groq_response(
        monkeypatch,
        {
            "intent": "required_contribution",
            "initial_amount": None,
            "monthly_contribution": None,
            "annual_return_percent": None,
            "monthly_return_percent": 1,
            "years": 2,
            "target_amount": 10_000,
        },
    )

    response = client.post(
        "/api/chat",
        json={
            "messages": [
                {
                    "role": "user",
                    "content": "Quanto preciso investir por mês para chegar a 10.000 em 2 anos, com 1% ao mês?",
                }
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "calculated"
    assert body["simulation"]["annual_return_percent"] == pytest.approx(
        12.682503013196978
    )
    assert body["simulation"]["monthly_contribution"] == 370.74
    assert "12,6825% ao ano efetivos" in body["reply"]
    assert "Aporte inicial: R$ 0,00" in body["reply"]
    assert "Prazo: 2 anos" in body["reply"]


def test_chat_extracts_and_calculates_two_comparison_scenarios(monkeypatch) -> None:
    mocked_groq_response(
        monkeypatch,
        {
            "intent": "compare_scenarios",
            "scenarios": [
                {
                    "name": "Conservador",
                    "initial_amount": 1000,
                    "monthly_contribution": 100,
                    "annual_return_percent": 5,
                    "years": 5,
                },
                {
                    "name": "Moderado",
                    "initial_amount": 1000,
                    "monthly_contribution": 100,
                    "annual_return_percent": 8,
                    "years": 5,
                },
            ],
        },
    )

    response = client.post(
        "/api/chat",
        json={
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Compare R$ 1.000 iniciais e R$ 100 por mês por 5 anos, "
                        "com retorno anual de 5% e 8%."
                    ),
                }
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "calculated"
    assert body["intent"] == "compare_scenarios"
    assert len(body["scenarios"]) == 2
    assert body["scenarios"][0]["name"] == "Conservador"
    assert body["scenarios"][1]["name"] == "Moderado"
    assert "aporte inicial" in body["reply"]
    assert "rentabilidade efetiva" in body["reply"]
    assert (
        body["scenarios"][0]["annual_return_percent"]
        != body["scenarios"][1]["annual_return_percent"]
    )


def test_chat_compares_three_rates_using_prior_simulation_context(monkeypatch) -> None:
    mocked_groq_response(
        monkeypatch,
        {
            "intent": "compare_scenarios",
            "scenarios": [
                {
                    "name": f"{rate}% ao ano",
                    "initial_amount": None,
                    "monthly_contribution": 1000,
                    "annual_return_percent": rate,
                    "years": 10,
                }
                for rate in (8, 10, 12)
            ],
        },
    )

    response = client.post(
        "/api/chat",
        json={
            "messages": [
                {
                    "role": "user",
                    "content": "Se eu investir 1000 todo mês quanto eu teria em 10 anos?",
                },
                {
                    "role": "assistant",
                    "content": "O saldo projetado foi calculado usando R$ 1.000 mensais por 10 anos.",
                },
                {"role": "user", "content": "Agora compare com taxas de 8, 10 e 12."},
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "calculated"
    assert body["intent"] == "compare_scenarios"
    assert len(body["scenarios"]) == 3
    assert [scenario["annual_return_percent"] for scenario in body["scenarios"]] == [
        8,
        10,
        12,
    ]
    assert all(scenario["monthly_contribution"] == 1000 for scenario in body["scenarios"])
    assert all(scenario["years"] == 10 for scenario in body["scenarios"])


def test_chat_defaults_omitted_comparison_amounts_and_rates_to_zero(monkeypatch) -> None:
    mocked_groq_response(
        monkeypatch,
        {
            "intent": "compare_scenarios",
            "scenarios": [
                {
                    "name": "Conservador",
                    "initial_amount": 1000,
                    "monthly_contribution": None,
                    "annual_return_percent": 5,
                    "years": 5,
                },
                {
                    "name": "Moderado",
                    "initial_amount": None,
                    "monthly_contribution": None,
                    "annual_return_percent": None,
                    "years": 5,
                },
            ],
        },
    )

    response = client.post(
        "/api/chat",
        json={
            "messages": [
                {
                    "role": "user",
                    "content": "Compare dois cenários de investimento.",
                }
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "calculated"
    assert body["scenarios"][0]["initial_amount"] == 1000
    assert body["scenarios"][1]["initial_amount"] == 0
    assert body["scenarios"][1]["monthly_contribution"] == 0
    assert body["scenarios"][1]["annual_return_percent"] == 0
    assert "rentabilidade não informada" in body["reply"]


def test_chat_calculates_months_to_target_with_zero_return(monkeypatch) -> None:
    mocked_groq_response(
        monkeypatch,
        {
            "intent": "time_to_target",
            "initial_amount": None,
            "monthly_contribution": 200,
            "annual_return_percent": None,
            "monthly_return_percent": None,
            "years": None,
            "target_amount": 10_000,
        },
    )

    response = client.post(
        "/api/chat",
        json={
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Em quantos meses consigo chegar a R$ 10 mil investindo "
                        "R$ 200 por mês?"
                    ),
                }
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "calculated"
    assert body["intent"] == "time_to_target"
    assert body["simulation"]["months_to_target"] == 50
    assert body["simulation"]["annual_return_percent"] == 0
    assert "50 meses" in body["reply"]


def test_chat_requires_either_target_or_period(monkeypatch) -> None:
    groq_client = mocked_groq_response(
        monkeypatch,
        {
            "intent": "simulate_balance",
            "initial_amount": None,
            "monthly_contribution": 200,
            "annual_return_percent": None,
            "monthly_return_percent": None,
            "years": None,
            "target_amount": None,
        },
        "Para continuar, preciso de uma meta de saldo ou de um prazo.",
    )

    response = client.post(
        "/api/chat",
        json={"messages": [{"role": "user", "content": "Quero investir R$ 200 por mês."}]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "needs_info"
    assert body["missing_fields"] == ["target_amount_or_years"]
    assert "meta de saldo ou de um prazo" in body["reply"]
    assert groq_client.chat.completions.create.call_count == 3
