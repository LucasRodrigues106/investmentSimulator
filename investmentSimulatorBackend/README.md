# Investment Simulator Backend

REST API in Python/FastAPI for investment projections.

## Run locally

From this directory, create and activate a virtual environment, then install dependencies:

```bash
python -m venv .venv
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Set `GROQ_API_KEY` in the same terminal before starting the server if you want
to use `/api/chat`:

```powershell
$env:GROQ_API_KEY = "your-groq-api-key"
```

```bash
export GROQ_API_KEY="your-groq-api-key"
```

The API is available at `http://localhost:8000`. Interactive documentation is at
`http://localhost:8000/docs`.

## Architecture

- `app/main.py` creates the FastAPI application, configures CORS, and registers
  the routers.
- `app/api/` contains the HTTP routes for chat, simulations, and health checks.
- `app/chat/handlers.py` dispatches tool intents and coordinates validation,
  calculations, and chat responses.
- `app/chat/formatting.py` formats currency, percentages, and annual return rates.
- `app/tools.py` defines the LLM tools and handles Groq tool-call requests and
  responses.
- `app/services/simulation.py` contains deterministic investment calculations.
- `app/schemas.py` defines and validates API and calculation data models.

## Endpoints

- `GET /api/health` — service health check.
- `POST /api/chat` — classifies the conversation and selects the appropriate
  calculation or responds conversationally.
- `POST /api/simulations` — calculate an investment projection.
- `POST /api/simulations/required-contribution` — calculate the monthly
  contribution needed to reach a target. Supply the period in `years` or
  `months`.
- `POST /api/simulations/time-to-target` — calculate how many months it takes to
  reach a target with a given initial amount and/or monthly contribution.
- `POST /api/simulations/compare` — calculate and compare 2 to 10 scenarios.

The chat uses Groq function calling for `simulate_balance`,
`required_contribution`, `time_to_target`, and `compare_scenarios`. The model
selects a function and supplies arguments; the API validates those arguments,
runs the deterministic calculator, then sends the tool result back to the model
for a natural-language response. Requests outside investment simulations are
answered with a fixed scope message; free-form model responses are not returned.

Example request:

```json
{
  "initial_amount": 1000,
  "monthly_contribution": 100,
  "annual_return_percent": 8,
  "years": 10
}
```

The annual return is interpreted as an effective annual rate and converted to a
monthly rate. Contributions are added at the end of each month. The response
includes the invested amount, projected balance, total return, and monthly
balances. Omitted initial amount, monthly contribution, and annual return default
to zero. A zero return represents a projection with no growth.

The chat accepts the conversation history:

```json
{
  "messages": [
    {
      "role": "user",
      "content": "Quanto preciso investir por mês para chegar a R$ 1 milhão em 10 anos?"
    }
  ]
}
```

For chat calculations, omitted monetary values and returns default to zero.
The user must provide at least a target balance or a period: with a period and
no target the chat projects the balance; with a target and no period, it
calculates the number of months to reach it when an initial or monthly
contribution is available. If neither a target nor period is given, the chat
asks for one. Send the assistant's `reply` and the user's next message as part
of the history on the next request.

Example request for the required-contribution endpoint:

```json
{
  "target_amount": 1000000,
  "initial_amount": 0,
  "annual_return_percent": 12,
  "years": 10
}
```

`initial_amount` can be omitted and defaults to `0`. The endpoint returns the
required `monthly_contribution` along with the projected balance and total
invested. Provide exactly one of `years` or `months`; existing requests using
`years` remain supported. If the initial amount or return is omitted, each
defaults to zero. Results are projections and do not account for taxes or fees.

For example, to reach R$ 10,000 in 6 months with no initial amount or return:

```json
{
  "target_amount": 10000,
  "months": 6
}
```

The required contribution is R$ 1,666.67 per month, assuming a 0% annual return.

Comparison requests contain 2 to 10 scenarios. Each needs a name, annual
period, and any omitted amount or return defaults to zero:

```json
{
  "scenarios": [
    {
      "name": "Conservador",
      "initial_amount": 1000,
      "monthly_contribution": 100,
      "annual_return_percent": 5,
      "years": 5
    },
    {
      "name": "Moderado",
      "initial_amount": 1000,
      "monthly_contribution": 100,
      "annual_return_percent": 8,
      "years": 5
    }
  ]
}
```

The chat can extract multiple scenarios from the conversation and return their
calculated summaries. If required information is missing from any scenario, it
asks for that information before calculating.
Each comparison result includes a `monthly_balances` array with the month,
amount invested to date, and balance for that scenario, so the frontend can
display or chart the cases month by month.

The chat can also project a changing monthly contribution using ordered
`contribution_phases`. For example, R$ 200 per month for 5 years followed by
R$ 400 per month for 15 years is calculated as a 20-year projection, carrying
the balance from the first phase into the second.

If annual return is missing, the chat assumes `0%` per year and states this in
the response. If the user gives a monthly return, the chat converts it to the equivalent
effective annual rate with `(1 + monthly_rate) ** 12 - 1` before calculating,
and states the conversion in its reply.
The time-to-target calculation searches up to 100 years and reports when a goal
cannot be reached within that range under the given assumptions.

## Tests

```bash
pytest
```
