"""FastAPI integration tests using the native PostgreSQL checkpointer."""
import asyncio
from contextlib import ExitStack, asynccontextmanager
import os
import unittest
from pathlib import Path
from uuid import uuid4

from psycopg import AsyncConnection, sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

import httpx

from backend.config import Settings
from backend.database import migrate
from backend.main import create_app
from backend.runs import graph_config
from backend.tests.provider_fixture import FixtureProvider, mock_research
from backend.tests.test_graph import FOUNDER

DATABASE = os.getenv("TEST_DATABASE_URL")


@asynccontextmanager
async def api(provider):
    app = create_app(Settings(_env_file=None, database_url=DATABASE), provider=provider)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://localhost"
    ) as client:
        yield app, client


async def wait_for(client, run_id, wanted):
    async with asyncio.timeout(30):
        while True:
            response = await client.get(f"/api/v1/runs/{run_id}")
            response.raise_for_status()
            run = response.json()
            if run["status"] != "running":
                if run["status"] != wanted:
                    raise AssertionError(f"Expected {wanted}, got {run['status']}")
                return run
            await asyncio.sleep(0.05)


@unittest.skipUnless(DATABASE, "Set TEST_DATABASE_URL to an isolated PostgreSQL database.")
class ApiTests(unittest.IsolatedAsyncioTestCase):
    def _setupAsyncioRunner(self):
        self._asyncioRunner = asyncio.Runner(loop_factory=asyncio.SelectorEventLoop)

    async def asyncSetUp(self):
        await migrate(DATABASE)
        stack = self.enterContext(ExitStack())
        for mock in mock_research():
            stack.enter_context(mock)

    async def test_review_survives_restart_and_exports_and_delete_work(self):
        first_provider = FixtureProvider(retry_pricing=True)
        async with api(first_provider) as (app, client):
            response = await client.post("/api/v1/runs", json=FOUNDER)
            self.assertEqual(response.status_code, 202, response.text)
            run_id = response.json()["run_id"]
            first = await wait_for(client, run_id, "awaiting_review")
            self.assertEqual(first_provider.calls["financial_projections"], 0)
            self.assertNotIn("evaluations", str(first))
            self.assertTrue(first["review"]["content"]["tiers"])
        second_provider = FixtureProvider()
        async with api(second_provider) as (app, client):
            self.assertEqual((await wait_for(client, run_id, "awaiting_review"))["review"], first["review"])
            url = f"/api/v1/runs/{run_id}"
            response = await client.post(f"{url}/resume", json={"review_id": first["review"]["id"],
                                               "decision": "revise", "feedback": "Reduce pricing to $100."})
            self.assertEqual(response.status_code, 202, response.text)
            revised = await wait_for(client, run_id, "awaiting_review")
            self.assertNotEqual(revised["review"]["id"], first["review"]["id"])
            response = await client.post(f"{url}/resume", json={"review_id": first["review"]["id"], "decision": "approve"})
            self.assertEqual(response.status_code, 409)
            response = await client.post(f"{url}/resume", json={"review_id": revised["review"]["id"], "decision": "approve"})
            self.assertEqual(response.status_code, 202, response.text)
            final = await wait_for(client, run_id, "succeeded")
            self.assertEqual(len([step for step in final["steps"] if step["status"] == "succeeded"]), 16)
            self.assertEqual(second_provider.calls["problem_refined"], 0)
            self.assertEqual(second_provider.calls["financial_projections"], 1)
            private = await app.state.runs.graph.aget_state(graph_config(run_id))
            self.assertTrue(private.values["outcomes"]["pricing_strategy"]["evaluations"])
            for fmt, signature in (("markdown", b"# "), ("pdf", b"%PDF-"), ("pptx", b"PK")):
                result = await client.get(f"{url}/exports/{fmt}")
                self.assertEqual(result.status_code, 200, result.text if result.status_code != 200 else "")
                self.assertTrue(result.content.startswith(signature))
            history = (await client.get("/api/v1/runs")).json()
            self.assertEqual(next(row for row in history["items"] if row["run_id"] == run_id)["status"], "succeeded")
            self.assertEqual((await client.delete(url)).status_code, 204)
            self.assertEqual((await client.get(url)).status_code, 404)
            self.assertFalse((await app.state.runs.graph.aget_state(graph_config(run_id))).values)

    async def test_explicit_resume_after_mid_run_restart_and_active_delete_conflict(self):
        provider = FixtureProvider(gate_agent="market_research")
        async with api(provider) as (app, client):
            response = await client.post("/api/v1/runs", json=FOUNDER)
            run_id = response.json()["run_id"]
            await asyncio.wait_for(provider.entered.wait(), 20)
            url = f"/api/v1/runs/{run_id}"
            self.assertEqual((await client.delete(url)).status_code, 409)
            self.assertEqual((await client.post(f"{url}/resume")).status_code, 409)
        next_provider = FixtureProvider()
        async with api(next_provider) as (app, client):
            await wait_for(client, run_id, "interrupted")
            response = await client.post(f"{url}/resume")
            self.assertEqual(response.status_code, 202, response.text)
            await wait_for(client, run_id, "awaiting_review")
            self.assertEqual(next_provider.calls["problem_refined"], 0)
            self.assertEqual(next_provider.calls["startup_idea"], 0)
            self.assertEqual((await client.delete(url)).status_code, 204)

    async def test_old_incomplete_checkpoint_remains_visible_without_resuming(self):
        async with api(FixtureProvider()) as (app, client):
            run_id = uuid4()
            manager = app.state.runs
            await manager.database.create(run_id, FOUNDER)
            await manager.graph.ainvoke({"founder": FOUNDER}, graph_config(run_id))
            checkpoint = await manager.graph.aget_state(graph_config(run_id))
            self.assertTrue(checkpoint.interrupts)
            pending = checkpoint.interrupts[0]
            url = f"/api/v1/runs/{run_id}"
            archive = await wait_for(client, run_id, "archived")
            self.assertIsNone(archive["review"])
            self.assertTrue(next(step for step in archive["steps"] if step["id"] == "problem_refined")["content"])
            approval = await client.post(f"{url}/resume", json={"review_id": pending.id, "decision": "approve"})
            self.assertEqual(approval.status_code, 409)
            self.assertEqual((await client.delete(url)).status_code, 204)

    async def test_invalid_submission_and_cross_origin_write_are_rejected(self):
        async with api(FixtureProvider()) as (app, client):
            self.assertEqual((await client.post("/api/v1/runs", json={"problem": "short"})).status_code, 422)
            response = await client.post("/api/v1/runs", json=FOUNDER, headers={"Origin": "https://elsewhere.example"})
            self.assertEqual(response.status_code, 403)
            response = await client.get("/api/v1/runs", headers={"Host": "elsewhere.example"})
            self.assertEqual(response.status_code, 400)

    async def test_legacy_import_is_additive_and_deletion_stays_deleted_after_setup(self):
        test_db = f"cofounder_archive_{uuid4().hex}"
        async with await AsyncConnection.connect(DATABASE, autocommit=True) as admin:
            await admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(test_db)))
            try:
                await self.check_archive(make_conninfo(DATABASE, dbname=test_db))
            finally:
                await admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(test_db)))

    async def check_archive(self, url):
        run_id = uuid4()
        legacy = Path(__file__).resolve().parents[2] / "migrations" / "000_legacy_worker.sql"
        completed = {"steps": [{"step_id": "problem_refined", "status": "succeeded"}],
                     "artifacts": [{"step_id": "problem_refined", "artifact_id": "problem_refined"}]}
        async with await AsyncConnection.connect(url, autocommit=True) as conn:
            await conn.execute(legacy.read_text(encoding="utf-8"))
            await conn.execute(
                "INSERT INTO v1_runs (run_id, owner_id, input, initial_snapshot, snapshot) VALUES (%s, %s, %s, %s, %s)",
                (run_id, "legacy-owner", Jsonb(FOUNDER), Jsonb({}), Jsonb(completed)))
            await conn.execute("INSERT INTO v1_artifacts VALUES (%s, %s, %s)",
                               (run_id, "problem_refined", Jsonb({"content": {"problem_refined": "Saved plan"}})))
            await migrate(url)
            app = create_app(Settings(_env_file=None, database_url=url), provider=FixtureProvider())
            path = f"/api/v1/runs/{run_id}"
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://localhost"
            ) as client:
                archived = (await client.get(path)).json()
                self.assertEqual(archived["status"], "archived")
                self.assertEqual(archived["steps"][0]["content"]["problem_refined"], "Saved plan")
                self.assertEqual((await client.post(f"{path}/resume")).status_code, 409)
                self.assertEqual((await client.delete(path)).status_code, 204)
                await migrate(url)
                self.assertEqual((await client.get(path)).status_code, 404)
            original = await conn.execute("SELECT count(*) FROM v1_artifacts WHERE run_id = %s", (run_id,))
            self.assertEqual((await original.fetchone())[0], 1)
