import math


def format_brl(value: float) -> str:
    formatted = f"{value:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"R$ {formatted}"


def resolve_annual_return(
    annual_return_percent: float | None,
    monthly_return_percent: float | None,
) -> tuple[float | None, bool]:
    if monthly_return_percent is None:
        return annual_return_percent, False

    effective_annual = (
        (1 + monthly_return_percent / 100) ** 12 - 1
    ) * 100
    if annual_return_percent is not None:
        rates_match = math.isclose(
            annual_return_percent,
            effective_annual,
            rel_tol=1e-4,
            abs_tol=0.01,
        )
        if not rates_match:
            return None, True
        return annual_return_percent, False

    return effective_annual, False


def format_percent(value: float) -> str:
    return f"{value:.4f}".rstrip("0").rstrip(".").replace(".", ",")
