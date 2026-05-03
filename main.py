"""End-to-end demo runner.

Flow:
  1. Spin up MockChain (or ArcChain if USE_REAL_CHAIN=true)
  2. Register 1 Client + 2 Workers + 2 Reviewers (so the Client has real candidates to pick from)
  3. Client drafts a JobSpec from a goal (LLM)
  4. Client picks best Worker + Reviewer by reputation
  5. Client funds escrow onchain
  6. Worker plans + executes (LLM)
  7. Reviewer audits against acceptance criteria (LLM)
  8. Settlement onchain (USDC payout or refund) + reputation updates

Run: `python main.py`
Optional CLI: `python main.py "summarize ERC-8004 vs ERC-721 in 5 bullets"`
"""
from __future__ import annotations

import os
import sys

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

load_dotenv()

from agents.client_agent import ClientAgent  # noqa: E402
from agents.reviewer_agent import ReviewerAgent  # noqa: E402
from agents.worker_agent import WorkerAgent  # noqa: E402
from core.chain import make_chain  # noqa: E402
from core.logger import log  # noqa: E402

console = Console()


DEFAULT_GOAL = (
    "Produce a concise comparison between Arc Network's ERC-8004 (agent identity) "
    "and ERC-8183 (job escrow) — what each standard solves and how they interact."
)


def banner(text: str) -> None:
    console.print(Panel.fit(text, border_style="cyan"))


def main() -> None:
    goal = " ".join(sys.argv[1:]).strip() or DEFAULT_GOAL
    banner("Arc Agent Marketplace — End-to-End Demo")
    console.print(f"[bold]Goal:[/bold] {goal}\n")

    chain = make_chain()
    real_chain = os.getenv("USE_REAL_CHAIN", "false").lower() == "true"

    # 1. Build agents.
    # On real chain each role has ONE wallet, so we spawn 1 worker + 1 reviewer.
    # On MockChain we spawn multiple so pick_best() has real candidates.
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

    # 2. Register all onchain (skip any already registered on a shared testnet).
    banner("Step 1 — Onchain Identity (ERC-8004)")
    for a in [client, *workers, *reviewers]:
        if chain.get_agent(a.address) is not None:
            log.info(f"[{a.name}] already registered onchain ({a.address[:12]}...) — skipping")
            continue
        a.register(metadata_uri=f"https://example.org/agents/{a.name}.json")

    # 3. Draft spec
    banner("Step 2 — Client drafts a Job Spec")
    spec = client.draft_spec(goal)
    console.print(Panel(spec.to_text(), title="Job Spec", border_style="green"))

    # 4. Pick best worker + reviewer
    banner("Step 3 — Client selects Worker + Reviewer by reputation")
    chosen_worker_meta = client.pick_best(chain.list_agents(role="worker"))
    chosen_reviewer_meta = client.pick_best(chain.list_agents(role="reviewer"))
    chosen_worker = next(w for w in workers if w.address == chosen_worker_meta.address)
    chosen_reviewer = next(r for r in reviewers if r.address == chosen_reviewer_meta.address)

    # 5. Fund escrow + assign
    banner("Step 4 — Fund Escrow (ERC-8183) & Assign")
    job_id = client.post_and_fund(spec)
    chain.assign(job_id, client.address, chosen_worker.address, chosen_reviewer.address)

    # 6. Worker executes
    banner("Step 5 — Worker executes")
    deliverable = chosen_worker.execute(job_id, spec.to_text())
    chain.submit(job_id, chosen_worker.address, deliverable)
    console.print(Panel(deliverable, title="Deliverable", border_style="yellow"))

    # 7. Reviewer audits
    banner("Step 6 — Reviewer audits")
    review = chosen_reviewer.audit(job_id, spec.to_text(), deliverable)

    # 8. Settle
    banner("Step 7 — Settlement")
    chain.review(job_id, chosen_reviewer.address, review.approved)

    # 9. Summary
    banner("Run Summary")
    job = chain.get_job(job_id)
    table = Table(show_header=True, header_style="bold magenta")
    table.add_column("Field")
    table.add_column("Value")
    table.add_row("Job ID", str(job.id))
    table.add_row("Status", job.status.name)
    table.add_row("Amount", f"{job.amount/1e6} USDC")
    table.add_row("Approved", str(review.approved))
    table.add_row("Score", f"{review.score}/100")
    table.add_row("Tx hashes", "\n".join(job.tx_hashes))
    console.print(table)

    # Reputation table
    rep = Table(title="Final Reputation", show_header=True, header_style="bold blue")
    rep.add_column("Agent"); rep.add_column("Role"); rep.add_column("Reputation"); rep.add_column("Jobs")
    for a in chain.list_agents():
        rep.add_row(a.name, a.role, f"{a.reputation/100:.1f}%", str(a.jobs_completed))
    console.print(rep)

    log_path = next((h.baseFilename for h in log.handlers if hasattr(h, "baseFilename")), None)  # type: ignore[attr-defined]
    if log_path:
        console.print(f"\n[dim]Full log saved to:[/dim] [bold]{log_path}[/bold]")
    console.print("[bold green]Done.[/bold green] Upload this log + your OpenRouter billing screenshot to MiMo.")


if __name__ == "__main__":
    main()
