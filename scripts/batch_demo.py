"""Batch runner: execute the full 3-agent demo across many varied goals.

Each run writes its own logs/run_<timestamp>.log and the output deliverable.
Uses MockChain by default (no gas cost) but REAL LLM for authentic reasoning.

Env respected:
    LLM_MOCK        -> "false" (forced here, we want real reasoning)
    USE_REAL_CHAIN  -> "false" (forced here to avoid burning testnet USDC)
    LLM_BASE_URL / LLM_API_KEY / LLM_MODEL -> as in .env

Usage:
    python scripts/batch_demo.py                 # run all 20 goals
    python scripts/batch_demo.py 5               # run only first 5
    python scripts/batch_demo.py --start 10 --count 5
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

load_dotenv()

# Force real LLM, mock chain — we want reasoning artifacts without spending USDC.
os.environ["LLM_MOCK"] = "false"
os.environ["USE_REAL_CHAIN"] = "false"

from agents.client_agent import ClientAgent  # noqa: E402
from agents.reviewer_agent import ReviewerAgent  # noqa: E402
from agents.worker_agent import WorkerAgent  # noqa: E402
from core.chain import make_chain  # noqa: E402
from core.logger import log  # noqa: E402


GOALS: list[str] = [
    "Compare Arc Network's ERC-8004 (agent identity) and ERC-8183 (job escrow) — what each standard solves and how they interact.",
    "List 5 concrete advantages of using USDC as a gas token vs a volatile native token.",
    "Summarize, in 4 bullets, the security implications of giving autonomous AI agents an onchain wallet.",
    "Design a 3-step onboarding flow for a new AI worker agent joining a decentralized marketplace.",
    "Produce a JSON schema describing an AgentCapabilityCard (name, skills, pricing, availability, reputation).",
    "Write a critique of reputation systems purely based on count-of-completed-jobs. Propose one concrete improvement.",
    "Explain to a non-technical founder why trustless escrow matters for AI-to-AI commerce. Keep under 120 words.",
    "List 6 failure modes of multi-agent systems when any agent can silently hang, and a mitigation for each.",
    "Compare optimistic vs pessimistic dispute resolution for agent jobs. Pick one for a low-value workload and defend it.",
    "Draft 5 acceptance criteria for 'summarize a legal contract in plain English' that a Reviewer Agent can check objectively.",
    "Propose a fee model where the protocol earns 2% on settled jobs without breaking single-digit USDC micro-jobs.",
    "Describe 3 concrete attacks a malicious Reviewer Agent could run and a structural defense against each.",
    "Outline an onchain data schema that lets 10k agents discover each other without a centralized registry.",
    "Contrast synchronous LLM reasoning vs agentic tool-use loops from an escrow-timeout perspective.",
    "Write a one-paragraph pitch for a grant reviewer explaining why Arc Network is the right L1 for AI agents.",
    "Identify the 3 riskiest lines of the JobEscrow.sol contract (any simplified ERC-8183) and suggest hardenings.",
    "Design a minimal reputation decay curve so inactive but previously-great agents don't dominate forever.",
    "List the 5 smallest UX frictions that block human principals from authorizing AI agents to transact on their behalf.",
    "Propose a JSON envelope for cross-agent messages that's replay-proof and signature-verifiable.",
    "Summarize in plain bullets: how would the Worker agent implement self-bidding on open jobs given fee + reputation?",
]


def run_one(chain, goal: str, idx: int) -> dict:
    """Run the full demo for a single goal on a fresh chain. Returns metrics."""
    client = ClientAgent(name=f"ClientAlice{idx}", role="client", chain=chain)
    workers = [
        WorkerAgent(name=f"WorkerBob{idx}", role="worker", chain=chain),
        WorkerAgent(name=f"WorkerCarol{idx}", role="worker", chain=chain),
    ]
    reviewers = [
        ReviewerAgent(name=f"ReviewerDave{idx}", role="reviewer", chain=chain),
        ReviewerAgent(name=f"ReviewerEve{idx}", role="reviewer", chain=chain),
    ]
    for a in [client, *workers, *reviewers]:
        a.register(metadata_uri=f"https://example.org/agents/{a.name}.json")

    spec = client.draft_spec(goal)

    cw = client.pick_best(chain.list_agents(role="worker"))
    cr = client.pick_best(chain.list_agents(role="reviewer"))
    worker = next(w for w in workers if w.address == cw.address)
    reviewer = next(r for r in reviewers if r.address == cr.address)

    job_id = client.post_and_fund(spec)
    chain.assign(job_id, client.address, worker.address, reviewer.address)

    deliverable = worker.execute(job_id, spec.to_text())
    chain.submit(job_id, worker.address, deliverable)

    review = reviewer.audit(job_id, spec.to_text(), deliverable)
    chain.review(job_id, reviewer.address, review.approved)

    return {
        "idx": idx,
        "goal": goal,
        "title": spec.title,
        "approved": review.approved,
        "score": review.score,
        "deliverable_chars": len(deliverable),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("count", nargs="?", type=int, default=len(GOALS),
                        help="How many goals to run (default: all)")
    parser.add_argument("--start", type=int, default=0, help="Start index")
    args = parser.parse_args()

    goals = GOALS[args.start:args.start + args.count]
    console = Console()
    console.print(f"[bold]Batch demo:[/bold] {len(goals)} run(s) starting at #{args.start + 1}\n")

    results: list[dict] = []
    t0 = time.time()

    for i, goal in enumerate(goals, start=args.start + 1):
        console.rule(f"[cyan]Run {i}/{args.start + len(goals)}[/cyan]")
        console.print(f"[dim]{goal}[/dim]\n")
        # Fresh chain per run isolates reputation + avoids pick_best() returning
        # an agent from a previous iteration that's no longer in our local list.
        chain = make_chain()
        try:
            r = run_one(chain, goal, i)
            results.append(r)
            verdict = "[green]APPROVED[/green]" if r["approved"] else "[red]REJECTED[/red]"
            console.print(f"  {verdict} · score {r['score']}/100 · {r['deliverable_chars']} chars\n")
        except Exception as e:  # noqa: BLE001
            log.exception(f"run {i} failed: {e}")
            results.append({"idx": i, "goal": goal, "error": str(e)})
            console.print(f"  [red]ERROR[/red] {e}\n")

    elapsed = time.time() - t0

    table = Table(title="Batch Summary", show_header=True, header_style="bold magenta")
    table.add_column("#"); table.add_column("Score"); table.add_column("Verdict")
    table.add_column("Title")
    ok = 0
    for r in results:
        if "error" in r:
            table.add_row(str(r["idx"]), "—", "[red]ERROR[/red]", r["error"][:60])
        else:
            v = "[green]OK[/green]" if r["approved"] else "[red]NO[/red]"
            if r["approved"]:
                ok += 1
            table.add_row(str(r["idx"]), f"{r['score']}/100", v, r["title"][:60])
    console.print(table)

    total = len([r for r in results if "error" not in r])
    console.print(
        f"\n[bold]Done in {elapsed:.1f}s[/bold] · {ok}/{total} approved · "
        f"logs under [bold]logs/[/bold]"
    )

    # Persist machine-readable summary for later analysis / README.
    out = Path("logs") / f"batch_summary_{int(t0)}.json"
    out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    console.print(f"Summary JSON: [bold]{out}[/bold]")


if __name__ == "__main__":
    main()
