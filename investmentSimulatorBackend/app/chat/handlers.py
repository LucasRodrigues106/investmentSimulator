from dataclasses import dataclass
from typing import Any, Callable

from fastapi import HTTPException
from groq import Groq
from pydantic import ValidationError

from app.chat.formatting import format_brl, format_percent, resolve_annual_return
from app.schemas import (
    ComparisonScenarioRequest,
    RequiredContributionRequest,
    ScheduledSimulationRequest,
    SimulationComparisonRequest,
    SimulationRequest,
    TimeToTargetRequest,
)
from app.services.simulation import (
    calculate_months_to_target,
    calculate_required_monthly_contribution,
    calculate_scheduled_simulation,
    calculate_simulation,
    compare_simulations,
)
from app.tools import (
    ChatIntent,
    complete_tool_response,
    generate_clarification_reply,
)


@dataclass
class ChatExecution:
    client: Groq
    history: list[dict[str, str]]
    tool_call: Any
    tool_name: str
    intent_data: ChatIntent


ChatHandler = Callable[[ChatExecution], dict[str, object]]


def _complete_tool_response(
    execution: ChatExecution,
    response: dict[str, object],
) -> dict[str, object]:
    return complete_tool_response(
        execution.client,
        execution.history,
        execution.tool_call,
        execution.tool_name,
        response,
    )


def _needs_info(
    execution: ChatExecution,
    reply: str,
    missing_fields: list[str],
) -> dict[str, object]:
    return _complete_tool_response(
        execution,
        {
            "status": "needs_info",
            "intent": execution.intent_data.intent,
            "reply": reply,
            "missing_fields": missing_fields,
        },
    )


def _rate_conflict_response(execution: ChatExecution) -> dict[str, object] | None:
    intent = execution.intent_data
    _, has_conflict = resolve_annual_return(
        intent.annual_return_percent,
        intent.monthly_return_percent,
    )
    if not has_conflict:
        return None

    converted_monthly = ((1 + intent.monthly_return_percent / 100) ** 12 - 1) * 100
    reply = generate_clarification_reply(
        execution.client,
        execution.history,
        [
            (
                f"esclarecer se deve usar {format_percent(intent.monthly_return_percent)}% "
                f"ao mês (equivalente a {format_percent(converted_monthly)}% ao ano "
                f"efetivos) ou {format_percent(intent.annual_return_percent)}% ao ano"
            )
        ],
        conflicting_return_rates=True,
    )
    return _needs_info(execution, reply, ["conflicting_return_rates"])


def _handle_comparison(execution: ChatExecution) -> dict[str, object]:
    intent = execution.intent_data
    scenarios = intent.scenarios or []
    if len(scenarios) < 2:
        return _needs_info(
            execution,
            (
                "Para comparar, informe pelo menos dois cenários e o prazo "
                "de cada um. Valores de aporte e rentabilidade não informados "
                "serão considerados zero."
            ),
            ["scenarios"],
        )
    if len(scenarios) > 10:
        return _needs_info(
            execution,
            (
                "Posso comparar até 10 cenários por vez. Envie um grupo menor "
                "de opções para continuar."
            ),
            ["scenarios"],
        )

    missing_fields: list[str] = []
    missing_descriptions: list[str] = []
    scenario_annual_rates: list[float] = []
    monthly_rate_notes: list[str] = []

    for index, scenario in enumerate(scenarios, start=1):
        prefix = f"scenario_{index}"
        annual_rate, has_rate_conflict = resolve_annual_return(
            scenario.annual_return_percent,
            scenario.monthly_return_percent,
        )
        rate_was_omitted = (
            scenario.annual_return_percent is None
            and scenario.monthly_return_percent is None
        )
        scenario_annual_rates.append(0.0 if annual_rate is None else annual_rate)

        if has_rate_conflict:
            missing_fields.append(f"{prefix}.conflicting_return_rates")
            missing_descriptions.append(
                f"cenário {index}: taxa mensal e anual informadas, "
                "que precisam ser esclarecidas"
            )
        elif scenario.monthly_return_percent is not None:
            monthly_rate_notes.append(
                f"Cenário {index}: "
                f"{format_percent(scenario.monthly_return_percent)}% ao mês equivale a "
                f"{format_percent(annual_rate)}% ao ano efetivos"
            )
        elif rate_was_omitted:
            monthly_rate_notes.append(
                f"Cenário {index}: rentabilidade não informada; considerado 0% ao ano"
            )

        if scenario.years is None:
            missing_fields.append(f"{prefix}.years")
            missing_descriptions.append(f"cenário {index}: prazo em anos")

    if missing_fields:
        conflicting_rates = any(
            field.endswith(".conflicting_return_rates") for field in missing_fields
        )
        reply = generate_clarification_reply(
            execution.client,
            execution.history,
            missing_descriptions,
            conflicting_return_rates=conflicting_rates,
        )
        return _needs_info(execution, reply, missing_fields)

    try:
        comparison_request = SimulationComparisonRequest(
            scenarios=[
                ComparisonScenarioRequest(
                    name=scenario.name or f"Cenário {index}",
                    initial_amount=scenario.initial_amount or 0,
                    monthly_contribution=scenario.monthly_contribution or 0,
                    annual_return_percent=scenario_annual_rates[index - 1],
                    years=scenario.years,
                )
                for index, scenario in enumerate(scenarios, start=1)
            ]
        )
        comparison = compare_simulations(comparison_request)
    except ValidationError as error:
        raise HTTPException(
            status_code=422,
            detail="Um ou mais valores dos cenários estão fora dos limites aceitos.",
        ) from error

    summary = "\n".join(
        f"- **{scenario.name}:** aporte inicial de "
        f"{format_brl(scenario.initial_amount)}, contribuição mensal de "
        f"{format_brl(scenario.monthly_contribution)}, rentabilidade efetiva de "
        f"{format_percent(scenario.annual_return_percent)}% ao ano, prazo de "
        f"{scenario.years} anos; total investido de "
        f"{format_brl(scenario.total_invested)}, saldo final de "
        f"{format_brl(scenario.final_balance)} e rendimento de "
        f"{format_brl(scenario.total_return)}."
        for scenario in comparison.scenarios
    )
    rate_note = (
        "**Premissas de rentabilidade:** "
        + "; ".join(monthly_rate_notes)
        + ".\n\n"
        if monthly_rate_notes
        else ""
    )
    return _complete_tool_response(
        execution,
        {
            "status": "calculated",
            "intent": intent.intent,
            "reply": f"{rate_note}**Resumo dos dados usados na comparação:**\n{summary}",
            "scenarios": [
                scenario.model_dump() for scenario in comparison.scenarios
            ],
        },
    )


def _handle_time_to_target(execution: ChatExecution) -> dict[str, object]:
    intent = execution.intent_data
    conflict_response = _rate_conflict_response(execution)
    if conflict_response is not None:
        return conflict_response

    annual_rate, _ = resolve_annual_return(
        intent.annual_return_percent,
        intent.monthly_return_percent,
    )
    annual_rate = 0.0 if annual_rate is None else annual_rate
    if intent.target_amount is None:
        return _needs_info(
            execution,
            generate_clarification_reply(
                execution.client,
                execution.history,
                ["o valor da meta de saldo"],
            ),
            ["target_amount"],
        )

    try:
        time_request = TimeToTargetRequest(
            target_amount=intent.target_amount,
            initial_amount=intent.initial_amount or 0,
            monthly_contribution=intent.monthly_contribution or 0,
            annual_return_percent=annual_rate,
        )
        result = calculate_months_to_target(time_request)
    except ValidationError as error:
        raise HTTPException(
            status_code=422,
            detail="Um ou mais valores estão fora dos limites aceitos pelo simulador.",
        ) from error

    if result is None:
        return _needs_info(
            execution,
            (
                "Com os valores informados e rentabilidade de "
                f"{format_percent(annual_rate)}% ao ano, a meta não é alcançada "
                "em até 100 anos. Aumente o aporte ou informe outra rentabilidade "
                "para eu recalcular."
            ),
            ["target_not_reached"],
        )

    rate_was_omitted = (
        intent.annual_return_percent is None
        and intent.monthly_return_percent is None
    )
    if intent.monthly_return_percent is not None:
        rate_note = (
            f"A taxa de {format_percent(intent.monthly_return_percent)}% ao mês "
            f"equivale a {format_percent(annual_rate)}% ao ano efetivos."
        )
    elif rate_was_omitted:
        rate_note = "Rentabilidade não informada; considerei 0% ao ano."
    else:
        rate_note = f"Rentabilidade considerada: {format_percent(annual_rate)}% ao ano."

    years = result.months_to_target // 12
    remaining_months = result.months_to_target % 12
    time_description = (
        f"{result.months_to_target} meses"
        + (
            f" ({years} anos e {remaining_months} meses)"
            if years and remaining_months
            else f" ({years} anos)"
            if years
            else ""
        )
    )
    return _complete_tool_response(
        execution,
        {
            "status": "calculated",
            "intent": intent.intent,
            "reply": (
                f"{rate_note}\n\n"
                "**Resumo dos dados usados:**\n"
                f"- Meta: {format_brl(result.target_amount)}\n"
                f"- Aporte inicial: {format_brl(result.initial_amount)}\n"
                f"- Contribuição mensal: {format_brl(result.monthly_contribution)}\n"
                f"- Total investido ao atingir a meta: "
                f"{format_brl(result.total_invested)}\n\n"
                f"**Prazo estimado para alcançar a meta:** {time_description}."
            ),
            "simulation": result.model_dump(),
        },
    )


def _handle_projection(
    execution: ChatExecution,
    *,
    required_contribution: bool,
) -> dict[str, object]:
    intent = execution.intent_data
    conflict_response = _rate_conflict_response(execution)
    if conflict_response is not None:
        return conflict_response

    annual_rate, _ = resolve_annual_return(
        intent.annual_return_percent,
        intent.monthly_return_percent,
    )
    annual_rate = 0.0 if annual_rate is None else annual_rate
    rate_was_omitted = (
        intent.annual_return_percent is None
        and intent.monthly_return_percent is None
    )

    if required_contribution:
        initial_amount = 0 if intent.initial_amount is None else intent.initial_amount
        missing = []
        if intent.target_amount is None:
            missing.append("target_amount")
        if intent.years is None and intent.months is None:
            missing.append("period")
    else:
        initial_amount = intent.initial_amount or 0
        missing = ["years"] if intent.years is None else []
    if missing:
        field_names = {
            "years": "o prazo em anos",
            "target_amount": "o valor da meta",
            "period": "o prazo em anos ou meses",
        }
        reply = generate_clarification_reply(
            execution.client,
            execution.history,
            [field_names[field] for field in missing],
        )
        return _needs_info(execution, reply, missing)

    try:
        if required_contribution:
            result = calculate_required_monthly_contribution(
                RequiredContributionRequest(
                    target_amount=intent.target_amount,
                    initial_amount=initial_amount,
                    annual_return_percent=annual_rate,
                    years=intent.years,
                    months=intent.months,
                )
            )
            rate_note = (
                f"**Conversão da taxa:** "
                f"{format_percent(intent.monthly_return_percent)}% ao mês equivale "
                f"a {format_percent(annual_rate)}% ao ano efetivos.\n\n"
                if intent.monthly_return_percent is not None
                else (
                    "**Rentabilidade não informada; considerei 0% ao ano.**\n\n"
                    if rate_was_omitted
                    else ""
                )
            )
            period_description = (
                f"{result.months} meses"
                if intent.months is not None
                else f"{result.years} anos"
            )
            return _complete_tool_response(
                execution,
                {
                    "status": "calculated",
                    "intent": intent.intent,
                    "reply": (
                        rate_note
                        + "**Resumo dos dados usados:**\n"
                        f"- Meta: {format_brl(result.target_amount)}\n"
                        f"- Aporte inicial: {format_brl(result.initial_amount)}\n"
                        f"- Rentabilidade efetiva: "
                        f"{format_percent(result.annual_return_percent)}% ao ano\n"
                        f"- Prazo: {period_description}\n\n"
                        f"**Aporte mensal necessário:** "
                        f"{format_brl(result.monthly_contribution)}."
                    ),
                    "simulation": result.model_dump(),
                },
            )

        result = calculate_simulation(
            SimulationRequest(
                initial_amount=initial_amount,
                monthly_contribution=intent.monthly_contribution or 0,
                annual_return_percent=annual_rate,
                years=intent.years,
            )
        )
        rate_note = (
            f"**Conversão da taxa:** "
            f"{format_percent(intent.monthly_return_percent)}% ao mês equivale "
            f"a {format_percent(annual_rate)}% ao ano efetivos.\n\n"
            if intent.monthly_return_percent is not None
            else (
                "**Rentabilidade não informada; considerei 0% ao ano.**\n\n"
                if rate_was_omitted
                else ""
            )
        )
        return _complete_tool_response(
            execution,
            {
                "status": "calculated",
                "intent": intent.intent,
                "reply": (
                    rate_note
                    + "**Resumo dos dados usados:**\n"
                    f"- Aporte inicial: {format_brl(result.initial_amount)}\n"
                    f"- Contribuição mensal: "
                    f"{format_brl(result.monthly_contribution)}\n"
                    f"- Rentabilidade efetiva: "
                    f"{format_percent(result.annual_return_percent)}% ao ano\n"
                    f"- Prazo: {result.years} anos\n\n"
                    f"**Saldo final projetado:** {format_brl(result.final_balance)}."
                ),
                "simulation": result.model_dump(),
            },
        )
    except ValidationError as error:
        raise HTTPException(
            status_code=422,
            detail="Um ou mais valores estão fora dos limites aceitos pelo simulador.",
        ) from error


def _handle_required_contribution(execution: ChatExecution) -> dict[str, object]:
    return _handle_projection(execution, required_contribution=True)


def _handle_simulate_balance(execution: ChatExecution) -> dict[str, object]:
    if execution.intent_data.contribution_phases:
        return _handle_scheduled_simulation(execution)
    return _handle_projection(execution, required_contribution=False)


def _handle_scheduled_simulation(
    execution: ChatExecution,
) -> dict[str, object]:
    intent = execution.intent_data
    conflict_response = _rate_conflict_response(execution)
    if conflict_response is not None:
        return conflict_response

    annual_rate, _ = resolve_annual_return(
        intent.annual_return_percent,
        intent.monthly_return_percent,
    )
    annual_rate = 0.0 if annual_rate is None else annual_rate
    rate_was_omitted = (
        intent.annual_return_percent is None
        and intent.monthly_return_percent is None
    )

    try:
        request = ScheduledSimulationRequest(
            initial_amount=intent.initial_amount or 0,
            annual_return_percent=annual_rate,
            contribution_phases=[
                {"years": phase.years, "monthly_contribution": phase.monthly_contribution}
                for phase in intent.contribution_phases or []
            ],
        )
        result = calculate_scheduled_simulation(request)
    except ValidationError as error:
        raise HTTPException(
            status_code=422,
            detail="Um ou mais valores das etapas estão fora dos limites aceitos.",
        ) from error

    if intent.monthly_return_percent is not None:
        rate_note = (
            f"A taxa de {format_percent(intent.monthly_return_percent)}% ao mês "
            f"equivale a {format_percent(annual_rate)}% ao ano efetivos."
        )
    elif rate_was_omitted:
        rate_note = "Rentabilidade não informada; considerei 0% ao ano."
    else:
        rate_note = f"Rentabilidade considerada: {format_percent(annual_rate)}% ao ano."

    phase_summary = "\n".join(
        f"- Por {phase.years} anos: "
        f"{format_brl(phase.monthly_contribution)} por mês"
        for phase in result.contribution_phases
    )
    return _complete_tool_response(
        execution,
        {
            "status": "calculated",
            "intent": intent.intent,
            "reply": (
                f"{rate_note}\n\n"
                "**Etapas de aporte consideradas:**\n"
                f"{phase_summary}\n"
                f"- Aporte inicial: {format_brl(result.initial_amount)}\n"
                f"- Prazo total: {result.years} anos\n\n"
                f"**Total investido:** {format_brl(result.total_invested)}\n"
                f"**Saldo final projetado:** {format_brl(result.final_balance)}."
            ),
            "simulation": result.model_dump(),
        },
    )


CHAT_TOOL_HANDLERS: dict[str, ChatHandler] = {
    "compare_scenarios": _handle_comparison,
    "time_to_target": _handle_time_to_target,
    "required_contribution": _handle_required_contribution,
    "simulate_balance": _handle_simulate_balance,
}


def dispatch_chat_tool(execution: ChatExecution) -> dict[str, object]:
    intent = execution.intent_data
    if (
        intent.intent in {"simulate_balance", "required_contribution"}
        and intent.target_amount is not None
        and intent.years is None
        and intent.months is None
        and not intent.contribution_phases
        and (
            intent.initial_amount is not None
            or intent.monthly_contribution is not None
        )
    ):
        intent.intent = "time_to_target"

    if (
        intent.intent != "compare_scenarios"
        and intent.years is None
        and intent.months is None
        and intent.target_amount is None
        and not intent.contribution_phases
    ):
        reply = generate_clarification_reply(
            execution.client,
            execution.history,
            ["uma meta de saldo ou um prazo para a simulação"],
        )
        return _needs_info(execution, reply, ["target_amount_or_years"])

    handler = CHAT_TOOL_HANDLERS.get(intent.intent)
    if handler is None:
        raise HTTPException(
            status_code=502,
            detail="A IA selecionou uma ferramenta não suportada.",
        )
    return handler(execution)
