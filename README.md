# CoFounder-Agent

CoFounder-Agent turns a startup problem into a research-backed plan. Enter a problem and optionally an industry and geography. Sixteen agents develop the product, business, technical, and investor materials. Review the proposed pricing before the financial forecast runs, then browse results or download the plan.

The local application uses React, Vite, JavaScript, FastAPI, LangGraph, Pydantic, and PostgreSQL on Supabase. OpenRouter and opt-in Groq and Gemini free-tier access generate agent outputs. SerpAPI supplies search results and FRED supplies macroeconomic observations. ReportLab and python-pptx generate PDF and PowerPoint files.

## Architecture

```mermaid
flowchart LR
    Browser["React + Vite"] <-->|"REST and SSE"| API["FastAPI"]
    API --> Graph["LangGraph in the API process"]
    Graph --> Agents["16 agent subgraphs"]
    Agents --> Providers["OpenRouter, Groq, and Gemini generation"]
    Agents --> Research["SerpAPI and FRED"]
    API --> Meta["Supabase PostgreSQL · run metadata"]
    Graph --> Checkpoints["Supabase PostgreSQL · native async checkpointer"]
```

The browser submits runs over REST. An asynchronous task in FastAPI streams native LangGraph updates to connected clients. Closing the page or losing SSE leaves the run active in FastAPI. On reconnect, React reads the run snapshot and subscribes to new progress. Run snapshots, sources, results, and resumable state come from PostgreSQL. Live notifications stay in memory.

## Workflow

```mermaid
flowchart TD
    Refine["Problem Refiner"] --> Idea["Idea Generator"]
    Idea --> Market["Market Research"]
    Idea --> Competitors["Competitor Analysis"]
    Market --> Personas["Customer Personas"]
    Market --> Business["Business Model"]
    Competitors --> Business
    Personas --> Product["Product Designer"]
    Product --> Roadmap["MVP Roadmap"]
    Product --> Architecture["Technical Architecture"]
    Product --> Database["Database Schema"]
    Business --> Database
    Product --> Security["Security and Compliance"]
    Business --> Risks["Risk Analyst"]
    Business --> Pricing["Pricing Strategy"]
    Personas -. optional .-> Pricing
    Competitors -. optional .-> Pricing
    Pricing --> Review{"Pricing review"}
    Review -->|Request changes| Pricing
    Review -->|Approve| Forecast["Financial Projections"]
    Forecast --> Deck["Pitch Deck"]
    Forecast --> Summary["Executive Summary"]
    Risks -. optional .-> Summary
```

The [agent definitions](backend/graph/agents.py) list exact dependencies, including shared upstream inputs omitted from the diagram for readability. Market and competitor research can execute in parallel. The product and technical branches can also progress independently of the pricing and financial branch. Each branch writes its own entry in a typed state map with a reducer for parallel updates.

### How output checks work

1. Pydantic checks the required shape, types, and constraints before an output enters shared state.
2. Deterministic rules check fields where a program can reliably compare them. Examples include market sizing units, source URLs and claim paths, roadmap ordering and duration, required product features in the architecture, pricing, subscription revenue, costs, net profit, cumulative operating results, and selected investor metrics.

Financial Projections estimates active subscribers by tier and billing plan, along with monthly costs. The backend applies the founder-approved prices to calculate recognized subscription revenue, profit, year-end ARR, and break-even.

LangGraph routes failed evaluations back to the affected agent with feedback. The default is two retries after the initial attempt. Outputs that exhaust retries are withheld. Required dependents skip their work, and agents with missing optional context may proceed with a warning. The run can still retain verified independent results and produce partial downloads.

If an agent fails, check the FastAPI terminal. Each rejected attempt has a separate block with the agent name, run ID, failed check, retry decision, and one line per issue. Provider warnings include the agent, generation attempt, model, and HTTP status when available.

If providers are temporarily unavailable, LangGraph retries the affected generation call after 30 seconds, then 60 seconds, keeping any correction feedback. A provider's retry or quota-reset time takes precedence. The saved deadline survives a restart when the run is explicitly resumed.

The shared HTTP client routes each agent by task. Problem Refiner and Idea Generator are standard tasks. Market Research, Pricing Strategy, Financial Projections, Technical Architecture, Database Schema, Security and Compliance, Pitch Deck, and Executive Summary are complex tasks.

| Tier | OpenRouter | Groq Free plan | Gemini Free tier |
| --- | --- | --- | --- |
| Standard | `baidu/ernie-5.5-flash-preview:free` | `openai/gpt-oss-20b` | `gemini-3.5-flash-lite` |
| Complex | `nvidia/nemotron-3.5-super-vl:free` | `openai/gpt-oss-120b` | `gemini-3.6-flash` |

Standard work tries Groq, OpenRouter, then Gemini. Complex work tries Gemini, OpenRouter, then Groq. The client skips providers that are disabled or missing credentials. Temporary failures and quota or availability errors can fall back within the same tier. Retries are bounded and respect `Retry-After` when retrying the provider that returned it.

For a standard task with attempts remaining, OpenRouter can also try `particle-ai/particle-1:free` when the primary model is unavailable or its upstream provider is at capacity. OpenRouter applies account limits across free models. The running backend remembers an account reset and skips OpenRouter on new requests until that reset. When another provider can be retried sooner, the workflow uses the shorter cooldown.

Source records retain the actual URLs, available titles, snippets, and dates. Claim links must point to retrieved URLs. Estimates and assumptions remain visible where relevant. Schema and deterministic checks establish structural and logical validity. Factual accuracy still depends on the quality of the supplied evidence.

### Pricing, persistence, and history

The pricing subgraph evaluates a draft before a dedicated review node calls LangGraph `interrupt()`. Approval publishes the draft for the financial and investor agents. A change request sends the founder’s feedback and previous draft to the pricing agent, which generates and evaluates a replacement before interrupting again.

The run UUID is the LangGraph thread ID. LangGraph’s official asynchronous PostgreSQL checkpointer persists the run in the private `cofounder` schema. After a restart, an active run with a valid checkpoint shows **Resume run**. Paused pricing reviews reopen directly. A restart can repeat an external request that was in flight when the process stopped.

The setup command creates the private schema, the run metadata table, and the native checkpoint tables. On first setup, it copies available results from the previous schema into read-only saved runs. Those results appear in history. Deleting a saved run removes its local application copy while the original legacy tables and checkpoints remain intact. Deleting a current run removes the row and its native checkpoints in one transaction. [Supabase PostgreSQL connection guide](https://supabase.com/docs/guides/database/connecting-to-postgres) · [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)

## Run locally on Windows

Install Python 3.11 and Node.js 22. From the repository root in PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
if (!(Test-Path backend\.env)) { Copy-Item backend\.env.example backend\.env }
```

Fill in `backend/.env`. If the file already exists, edit it directly. Use the Supabase **Connect** dialog to select the direct connection or IPv4 session pooler on port 5432. Use a backend database role that can create and own the private schema and checkpoint tables. To import older runs, it also needs read access to the previous run and artifact tables.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Required. Supabase PostgreSQL connection string, including the project’s TLS settings. |
| `OPENROUTER_API_KEY` | Enables OpenRouter's free model variants. Configure at least one generation provider. |
| `GROQ_API_KEY` and `GROQ_FREE_PLAN` | Optional. Set `GROQ_FREE_PLAN=true` only for a key from a Groq Free plan project. Groq model IDs are shared across plans. |
| `GOOGLE_AI_API_KEY` and `GOOGLE_AI_FREE_PLAN` | Optional. Set `GOOGLE_AI_FREE_PLAN=true` only for a key from a Google AI Studio Free tier project. `GOOGLE_AI_API_KRY` and `GEMINI_API_KEY` are also accepted. [Google AI Studio projects](https://aistudio.google.com/projects) |
| `SERPAPI_API_KEY` | Enables search evidence. |
| `FRED_API_KEY` | Enables macroeconomic evidence. |
| `EVALUATION_RETRIES` | Optional. Defaults to 2, accepts 0–2. |
| `MAX_CONCURRENT_RUNS` | Optional. Defaults to 2. |
| `PROVIDER_TIMEOUT_SECONDS` | Optional. Defaults to 60 seconds per completion, including retries. |

Initialize the database and start FastAPI:

```powershell
.\.venv\Scripts\python.exe -m backend.database
.\.venv\Scripts\python.exe -m backend.main
```

In a second terminal, from the repository root:

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). FastAPI listens on `127.0.0.1:8000`. The local Vite server proxies API requests. Keep both servers on loopback and keep the database connection string and provider keys in the backend environment.

## Checks

Use a disposable PostgreSQL database for integration tests. The optional `docker-compose.yml` can start a local database for testing. The browser test starts real FastAPI and Vite servers with test-only provider responses and uses PostgreSQL for checkpoints and run history. GitHub Actions runs the same checks with a disposable database.

```powershell
$env:TEST_DATABASE_URL = 'postgresql://dev:devpassword@127.0.0.1:5432/cofounder_db'
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
$env:TEST_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
Set-Location frontend
npm.cmd run lint
npm.cmd test
npm.cmd run build
npx.cmd playwright install chromium
npm.cmd run test:browser
```

## Known limitations

- Research coverage depends on the available evidence, provider quotas, and results. Financial projections are estimates. The forecast validates recurring tier revenue and operating profit and identifies other revenue as an exclusion.
- An interrupted run needs a native checkpoint from the current workflow version for explicit resumption. Incomplete runs from an earlier version appear as saved runs in history. The backend tracks active runs in one process.
- Older saved runs are available for viewing and deletion from local history. Resumption and exports are available for compatible current runs.
