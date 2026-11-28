"""Run snapshots and live notifications around the compiled LangGraph."""
import asyncio
from dataclasses import dataclass, field
import logging

from langgraph.types import Command

from backend.agents.types import is_web_url
from backend.graph.agents import AGENTS
from backend.graph.workflow import PRICING, WORKFLOW_VERSION

LOGGER = logging.getLogger(__name__)
AGENT_STATUS = {"agent_started": "running", "agent_retrying": "retrying"}


def graph_config(run_id):
    return {"configurable": {"thread_id": str(run_id)}, "recursion_limit": 100}


@dataclass
class Execution:
    resumed: bool
    task: asyncio.Task | None = None
    steps: dict[str, str] = field(default_factory=dict)
    listeners: set[asyncio.Queue] = field(default_factory=set)

    def notify(self, event):
        for queue in self.listeners:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(event)


class RunManager:
    def __init__(self, database, graph, max_runs):
        self.database = database
        self.graph = graph
        self.max_runs = max_runs
        self.active: dict = {}
        self.lock = asyncio.Lock()

    def start(self, run_id, graph_input, *, resumed=False):
        if not resumed:
            graph_input = {**graph_input, "workflow_version": WORKFLOW_VERSION}
        execution = Execution(resumed=resumed)
        self.active[run_id] = execution
        execution.task = asyncio.create_task(self.execute(run_id, graph_input, execution))

    async def execute(self, run_id, graph_input, execution):
        try:
            async for namespace, mode, data in self.graph.astream(
                graph_input, graph_config(run_id), stream_mode=["custom", "updates"], subgraphs=True, durability="sync"
            ):
                if mode == "custom":
                    execution.steps[data["agent"]] = AGENT_STATUS[data["type"]]
                    execution.notify(data)
                elif not namespace:
                    for agent, update in data.items():
                        if agent in AGENTS and update and agent in update.get("outcomes", {}):
                            status = update["outcomes"][agent]["status"]
                            execution.steps[agent] = status
                            event = {"succeeded": "agent_completed", "failed": "agent_failed", "skipped": "agent_skipped"}[status]
                            execution.notify({"type": event, "agent": agent})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LOGGER.error("Run %s stopped (%s)", run_id, type(exc).__name__)
        finally:
            event = "run_failed"
            try:
                checkpoint = await self.graph.aget_state(graph_config(run_id))
                status = checkpoint_status(checkpoint)
                event = {"awaiting_review": "pricing_review_required", "succeeded": "run_completed",
                         "partial": "run_partially_completed", "interrupted": "run_interrupted"}.get(status, "run_failed")
            except Exception as exc:
                LOGGER.error("Run %s checkpoint read failed (%s)", run_id, type(exc).__name__)
            finally:
                self.active.pop(run_id, None)
                execution.notify({"type": event})

    async def shutdown(self):
        tasks = [execution.task for execution in self.active.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def summary(self, row):
        run_id = row["run_id"]
        if row.get("archived"):
            status = "archived"
        elif run_id in self.active:
            status = "running"
        else:
            status = checkpoint_status(await self.graph.aget_state(graph_config(run_id)))
        return {"run_id": run_id, "created_at": row["created_at"], "input": row["input"], "status": status}

    async def snapshot(self, row):
        run_id = row["run_id"]
        archive = row["archive"]
        checkpoint = None if archive is not None else await self.graph.aget_state(graph_config(run_id))
        values = archive if archive is not None else checkpoint.values
        execution = self.active.get(run_id)
        status = ("archived" if archive is not None else
                  "running" if execution else checkpoint_status(checkpoint))
        outcomes = values.get("outcomes", {})
        steps = []
        known = list(AGENTS) + [name for name in outcomes if name not in AGENTS]
        for name in known:
            if archive is not None and name not in outcomes:
                continue
            spec = AGENTS.get(name)
            result = outcomes.get(name, {})
            step_status = result.get("status") or (execution.steps.get(name) if execution else None) or "pending"
            if step_status == "succeeded" and not result:
                step_status = "running"  # The streamed update can precede its checkpoint.
            steps.append({"id": name, "label": spec.label if spec else name.replace("_", " ").title(),
                          "phase": spec.phase if spec else "Saved results", "status": step_status,
                          **public_outcome(result)})
        review = None
        if status == "awaiting_review":
            pending = checkpoint.interrupts[0]
            review = {"id": pending.id, **pending.value}
            next(step for step in steps if step["id"] == PRICING)["status"] = "awaiting_review"
        return {"run_id": run_id, "input": row["input"], "created_at": row["created_at"], "status": status,
                "completed_at": values.get("completed_at"), "steps": steps, "review": review}

    async def resume(self, row, decision=None):
        if row["archive"] is not None:
            return False
        run_id = row["run_id"]
        checkpoint = await self.graph.aget_state(graph_config(run_id))
        status = checkpoint_status(checkpoint)
        if decision is None and status == "interrupted":
            self.start(run_id, None, resumed=True)
        elif (decision is not None and status == "awaiting_review"
              and checkpoint.interrupts[0].id == decision.review_id):
            self.start(run_id, Command(resume={decision.review_id: decision.model_dump()}), resumed=True)
        else:
            return False
        return True


def checkpoint_status(checkpoint):
    if (checkpoint.interrupts or checkpoint.next) and checkpoint.values.get("workflow_version") != WORKFLOW_VERSION:
        return "archived"
    if checkpoint.interrupts:
        return "awaiting_review"
    if checkpoint.next:
        return "interrupted"
    return checkpoint.values.get("status", "failed")


def public_outcome(result):
    data = {key: result[key] for key in ("content", "sources", "citations", "warnings") if key in result}
    legacy = result.get("legacy_research")
    if isinstance(legacy, dict):
        from backend.tools.fred_client import FRED_SERIES

        urls = legacy.get("serpapi_sources") or []
        sources = [{"url": url, "title": url} for url in urls if isinstance(url, str) and is_web_url(url)]
        fred = str(legacy.get("fred_data") or "")
        sources.extend({"url": f"https://fred.stlouisfed.org/series/{series}", "title": label}
                       for series, label in FRED_SERIES.items() if f"- {label}:" in fred)
        data["sources"] = sources
    return data
