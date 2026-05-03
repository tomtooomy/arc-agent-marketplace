"""FastAPI web app for the Arc Agent Marketplace.

Serves a production-grade landing page + live dApp dashboard that reads
real state from the deployed contracts on Arc Testnet.

Endpoints:
  GET  /                         — landing page (static HTML)
  GET  /api/stats                — aggregate onchain stats
  GET  /api/agents               — all registered agents w/ reputation
  GET  /api/jobs                 — all jobs (id, status, amount, tx, spec)
  POST /api/run                  — trigger a full demo run (mock or real)
  GET  /static/*                 — CSS/JS assets

Set USE_REAL_CHAIN / OPENROUTER_API_KEY / LLM_MOCK in .env.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

from agents.client_agent import ClientAgent  # noqa: E402
from agents.reviewer_agent import ReviewerAgent  # noqa: E402
from agents.worker_agent import WorkerAgent  # noqa: E402
from core.chain import make_chain  # noqa: E402
from core.logger import log  # noqa: E402


ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"

DEFAULT_GOAL = (
    "Produce a concise comparison between Arc Network's ERC-8004 (agent identity) "
    "and ERC-8183 (job escrow) — what each standard solves and how they interact."
)

EXPLORER = "https://testnet.arcscan.app"

app = FastAPI(title="Arc Agent Marketplace", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


# ---------------------------------------------------------------------------
# Read-only Arc Testnet client (independent from the demo-run chain toggle).
# We ALWAYS try to show live onchain data in the UI, even when the demo runner
# is set to MockChain. If the contracts aren't deployed yet, endpoints return
# an empty payload (never crash).
# ---------------------------------------------------------------------------
_arc_ro = None


def _get_arc_ro():
    """Lazy-init a read-only ArcChain-style client. Returns None if misconfigured."""
    global _arc_ro
    if _arc_ro is not None:
        return _arc_ro

    rpc = os.getenv("ARC_RPC_URL")
    reg_addr = os.getenv("AGENT_REGISTRY_ADDRESS")
    esc_addr = os.getenv("JOB_ESCROW_ADDRESS")
    if not (rpc and reg_addr and esc_addr):
        return None

    try:
        from web3 import Web3
        from core.abi import AGENT_REGISTRY_ABI, JOB_ESCROW_ABI

        w3 = Web3(Web3.HTTPProvider(rpc))
        if not w3.is_connected():
            return None
        registry = w3.eth.contract(
            address=Web3.to_checksum_address(reg_addr), abi=AGENT_REGISTRY_ABI
        )
        escrow = w3.eth.contract(
            address=Web3.to_checksum_address(esc_addr), abi=JOB_ESCROW_ABI
        )
        _arc_ro = {
            "w3": w3, "registry": registry, "escrow": escrow,
            "registry_addr": Web3.to_checksum_address(reg_addr),
            "escrow_addr": Web3.to_checksum_address(esc_addr),
            "usdc_addr": os.getenv("USDC_ADDRESS", ""),
            "chain_id": w3.eth.chain_id,
        }
        return _arc_ro
    except Exception as e:  # noqa: BLE001
        log.warning(f"arc read-only init failed: {e}")
        return None


JOB_STATUS_NAMES = ["Open", "Assigned", "Submitted", "Approved", "Rejected", "Settled"]


@app.get("/api/stats")
def api_stats() -> JSONResponse:
    arc = _get_arc_ro()
    if arc is None:
        return JSONResponse({
            "deployed": False,
            "chain_id": None,
            "total_agents": 0,
            "total_jobs": 0,
            "settled_jobs": 0,
            "total_usdc_volume": 0.0,
        })

    try:
        total_agents = int(arc["registry"].functions.totalAgents().call())
        total_jobs = int(arc["escrow"].functions.nextJobId().call())
        settled, volume = 0, 0
        for jid in range(1, total_jobs + 1):
            try:
                j = arc["escrow"].functions.getJob(jid).call()
                status, amount = int(j[7]), int(j[4])
                if status == 5:  # Settled
                    settled += 1
                volume += amount
            except Exception:
                continue
        return JSONResponse({
            "deployed": True,
            "chain_id": arc["chain_id"],
            "registry_addr": arc["registry_addr"],
            "escrow_addr": arc["escrow_addr"],
            "usdc_addr": arc["usdc_addr"],
            "explorer": EXPLORER,
            "total_agents": total_agents,
            "total_jobs": total_jobs,
            "settled_jobs": settled,
            "total_usdc_volume": volume / 1e6,
        })
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"deployed": False, "error": str(e)}, status_code=200)


@app.get("/api/agents")
def api_agents() -> JSONResponse:
    arc = _get_arc_ro()
    if arc is None:
        return JSONResponse({"agents": []})

    try:
        total = int(arc["registry"].functions.totalAgents().call())
        agents: list[dict[str, Any]] = []
        for i in range(total):
            addr = arc["registry"].functions.agentList(i).call()
            owner, name, role, uri, jobs_done, rep, exists = \
                arc["registry"].functions.getAgent(addr).call()
            if not exists:
                continue
            agents.append({
                "address": owner,
                "name": name,
                "role": role,
                "metadata_uri": uri,
                "jobs_completed": int(jobs_done),
                "reputation": int(rep) / 100.0,  # as percent
                "explorer_url": f"{EXPLORER}/address/{owner}",
            })
        return JSONResponse({"agents": agents})
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"agents": [], "error": str(e)}, status_code=200)


@app.get("/api/jobs")
def api_jobs() -> JSONResponse:
    arc = _get_arc_ro()
    if arc is None:
        return JSONResponse({"jobs": []})

    try:
        total = int(arc["escrow"].functions.nextJobId().call())
        jobs: list[dict[str, Any]] = []
        for jid in range(1, total + 1):
            j = arc["escrow"].functions.getJob(jid).call()
            jobs.append({
                "id": int(j[0]),
                "client": j[1],
                "worker": j[2],
                "reviewer": j[3],
                "amount_usdc": int(j[4]) / 1e6,
                "spec": j[5],
                "deliverable": j[6],
                "status": JOB_STATUS_NAMES[int(j[7])] if int(j[7]) < len(JOB_STATUS_NAMES) else str(j[7]),
                "created_at": int(j[8]),
            })
        return JSONResponse({"jobs": list(reversed(jobs))})
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"jobs": [], "error": str(e)}, status_code=200)


# ---------------------------------------------------------------------------
# Demo runner — produces event stream
# ---------------------------------------------------------------------------
class RunPayload(BaseModel):
    goal: str | None = None
    mock: bool = True


def _run_demo(goal: str, *, use_mock_llm: bool) -> list[dict[str, Any]]:
    prev_mock = os.environ.get("LLM_MOCK")
    # Explicitly set on both branches so the UI toggle is authoritative per-request.
    os.environ["LLM_MOCK"] = "true" if use_mock_llm else "false"

    events: list[dict[str, Any]] = []
    try:
        chain = make_chain()
        real_chain = os.getenv("USE_REAL_CHAIN", "false").lower() == "true"

        events.append({"step": "setup",
                       "chain": "Arc Testnet" if real_chain else "MockChain (in-memory)",
                       "goal": goal})

        client = ClientAgent(name="ClientAlice", role="client", chain=chain)
        if real_chain:
            workers = [WorkerAgent(name="WorkerBob", role="worker", chain=chain)]
            reviewers = [ReviewerAgent(name="ReviewerDave", role="reviewer", chain=chain)]
        else:
            workers = [
                WorkerAgent(name="WorkerBob", role="worker", chain=chain),
                WorkerAgent(name="WorkerCarol", role="worker", chain=chain),
            ]
            reviewers = [
                ReviewerAgent(name="ReviewerDave", role="reviewer", chain=chain),
                ReviewerAgent(name="ReviewerEve", role="reviewer", chain=chain),
            ]

        for a in [client, *workers, *reviewers]:
            if chain.get_agent(a.address) is None:
                a.register(metadata_uri=f"https://example.org/agents/{a.name}.json")
            events.append({"step": "register", "agent": a.name,
                           "role": a.role, "address": a.address})

        spec = client.draft_spec(goal)
        events.append({"step": "spec", "title": spec.title,
                       "format": spec.deliverable_format,
                       "criteria": spec.acceptance_criteria,
                       "budget_usdc": spec.max_budget_usdc})

        chosen_w_meta = client.pick_best(chain.list_agents(role="worker"))
        chosen_r_meta = client.pick_best(chain.list_agents(role="reviewer"))
        chosen_worker = next(w for w in workers if w.address == chosen_w_meta.address)
        chosen_reviewer = next(r for r in reviewers if r.address == chosen_r_meta.address)
        events.append({"step": "select",
                       "worker": chosen_worker.name,
                       "reviewer": chosen_reviewer.name})

        job_id = client.post_and_fund(spec)
        chain.assign(job_id, client.address, chosen_worker.address, chosen_reviewer.address)
        events.append({"step": "assign", "job_id": job_id,
                       "amount_usdc": spec.max_budget_usdc})

        deliverable = chosen_worker.execute(job_id, spec.to_text())
        chain.submit(job_id, chosen_worker.address, deliverable)
        events.append({"step": "deliver", "job_id": job_id,
                       "deliverable": deliverable, "chars": len(deliverable)})

        review = chosen_reviewer.audit(job_id, spec.to_text(), deliverable)
        events.append({"step": "review", "approved": review.approved,
                       "score": review.score, "rationale": review.rationale,
                       "details": review.raw.get("criteria_results", [])})

        chain.review(job_id, chosen_reviewer.address, review.approved)

        job = chain.get_job(job_id)
        reps = [
            {"name": a.name, "role": a.role,
             "reputation": a.reputation / 100, "jobs": a.jobs_completed}
            for a in chain.list_agents()
        ]
        events.append({
            "step": "done",
            "job": {
                "id": job.id, "status": job.status.name,
                "amount_usdc": job.amount / 1e6,
                "tx_hashes": job.tx_hashes,
                "explorer_tx_urls": [
                    f"{EXPLORER}/tx/0x{h.lstrip('0x')}" if real_chain else ""
                    for h in job.tx_hashes
                ],
            },
            "approved": review.approved,
            "score": review.score,
            "reputations": reps,
            "real_chain": real_chain,
        })
        return events
    finally:
        # Always restore env regardless of branch taken above.
        if prev_mock is None:
            os.environ.pop("LLM_MOCK", None)
        else:
            os.environ["LLM_MOCK"] = prev_mock
        # Drop cached client so next request picks up current env (e.g. provider change)
        import core.llm as _llm_mod
        _llm_mod._client = None


@app.post("/api/run")
def api_run(payload: RunPayload) -> JSONResponse:
    goal = (payload.goal or "").strip() or DEFAULT_GOAL
    try:
        events = _run_demo(goal, use_mock_llm=payload.mock)
        return JSONResponse({"ok": True, "events": events})
    except Exception as e:  # noqa: BLE001
        log.exception("demo failed")
        return JSONResponse({"ok": False, "error": str(e)}, status_code=500)


@app.get("/api/config")
def api_config() -> JSONResponse:
    """Expose safe-to-share config for the UI."""
    return JSONResponse({
        "default_goal": DEFAULT_GOAL,
        "explorer": EXPLORER,
        "use_real_chain": os.getenv("USE_REAL_CHAIN", "false").lower() == "true",
        "has_openrouter_key": bool(os.getenv("OPENROUTER_API_KEY")),
    })


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


if __name__ == "__main__":
    import uvicorn
    # Local dev defaults to 127.0.0.1:8000. In containers / Fly.io we respect
    # HOST + PORT env vars so the app binds to the right interface.
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("webapp:app", host=host, port=port, reload=False, log_level="info")
