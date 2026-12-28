from pydantic import BaseModel, Field, field_validator, model_validator


class SimulationRequest(BaseModel):
    initial_amount: float = Field(
        default=0,
        ge=0,
        description="Initial investment. Defaults to zero when omitted.",
    )
    monthly_contribution: float = Field(
        default=0,
        ge=0,
        description="Monthly investment. Defaults to zero when omitted.",
    )
    annual_return_percent: float = Field(
        default=0,
        ge=-99.99,
        le=1000,
        description="Effective annual return percentage. Defaults to zero.",
    )
    years: int = Field(ge=1, le=100)

    @field_validator("initial_amount", "monthly_contribution", mode="before")
    @classmethod
    def empty_amount_is_zero(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return 0
        if value is None:
            return 0
        return value


class MonthlyBalance(BaseModel):
    month: int
    invested_amount: float
    balance: float


class SimulationResponse(BaseModel):
    initial_amount: float
    monthly_contribution: float
    annual_return_percent: float
    years: int
    total_invested: float
    final_balance: float
    total_return: float
    monthly_balances: list[MonthlyBalance]


class ScheduledContributionPhase(BaseModel):
    years: int = Field(ge=1, le=100)
    monthly_contribution: float = Field(ge=0)


class ScheduledSimulationRequest(BaseModel):
    initial_amount: float = Field(default=0, ge=0)
    annual_return_percent: float = Field(default=0, ge=-99.99, le=1000)
    contribution_phases: list[ScheduledContributionPhase] = Field(
        min_length=2,
        max_length=20,
    )

    @model_validator(mode="after")
    def limit_total_duration(self) -> "ScheduledSimulationRequest":
        if sum(phase.years for phase in self.contribution_phases) > 100:
            raise ValueError("The total scheduled period cannot exceed 100 years.")
        return self


class ScheduledSimulationResponse(BaseModel):
    initial_amount: float
    annual_return_percent: float
    years: int
    contribution_phases: list[ScheduledContributionPhase]
    total_invested: float
    final_balance: float
    total_return: float
    monthly_balances: list[MonthlyBalance]


class ComparisonScenarioRequest(SimulationRequest):
    name: str = Field(min_length=1, max_length=80)


class SimulationComparisonRequest(BaseModel):
    scenarios: list[ComparisonScenarioRequest] = Field(min_length=2, max_length=10)


class ComparisonScenarioResult(BaseModel):
    name: str
    initial_amount: float
    monthly_contribution: float
    annual_return_percent: float
    years: int
    total_invested: float
    final_balance: float
    total_return: float
    monthly_balances: list[MonthlyBalance]


class SimulationComparisonResponse(BaseModel):
    scenarios: list[ComparisonScenarioResult]


class RequiredContributionRequest(BaseModel):
    target_amount: float = Field(gt=0, description="Target balance in currency units.")
    initial_amount: float = Field(
        default=0,
        ge=0,
        description="Initial investment. Defaults to zero when omitted.",
    )
    annual_return_percent: float = Field(
        default=0,
        ge=-99.99,
        le=1000,
        description="Effective annual return percentage. Defaults to zero.",
    )
    years: int | None = Field(default=None, ge=1, le=100)
    months: int | None = Field(default=None, ge=1, le=1200)

    @model_validator(mode="after")
    def require_one_duration(self) -> "RequiredContributionRequest":
        if (self.years is None) == (self.months is None):
            raise ValueError("Provide exactly one of years or months.")
        return self


class RequiredContributionResponse(BaseModel):
    target_amount: float
    initial_amount: float
    annual_return_percent: float
    years: int | float
    months: int
    monthly_contribution: float
    total_invested: float
    projected_balance: float
    total_return: float


class TimeToTargetRequest(BaseModel):
    target_amount: float = Field(gt=0)
    initial_amount: float = Field(default=0, ge=0)
    monthly_contribution: float = Field(default=0, ge=0)
    annual_return_percent: float = Field(default=0, ge=-99.99, le=1000)


class TimeToTargetResponse(BaseModel):
    target_amount: float
    initial_amount: float
    monthly_contribution: float
    annual_return_percent: float
    months_to_target: int
    total_invested: float
    final_balance: float
    total_return: float
    monthly_balances: list[MonthlyBalance]
