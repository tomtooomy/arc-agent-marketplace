"""Register the three demo agents (client, worker, reviewer) onchain.

Run AFTER `scripts/deploy.py` has deployed AgentRegistry + JobEscrow and their
addresses are set in .env, and CLIENT/WORKER/REVIEWER_PRIVATE_KEY are funded.

Usage:
    python scripts/register_agents.py

Each wallet sends its OWN tx to AgentRegistry.register(), because onchain
identity is tied to msg.sender. Safe to re-run: already-registered agents are
skipped.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# Allow running as a plain script: `python scripts/register_agents.py`.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

load_dotenv()

# Force real chain no matter what USE_REAL_CHAIN says.
os.environ["USE_REAL_CHAIN"] = "true"

from core.chain import make_chain  # noqa: E402
from core.logger import log  # noqa: E402


AGENTS = [
    ("ClientAlice",    "client",   "https://example.org/agents/ClientAlice.json"),
    ("WorkerBob",      "worker",   "https://example.org/agents/WorkerBob.json"),
    ("ReviewerDave",   "reviewer", "https://example.org/agents/ReviewerDave.json"),
]


def main() -> None:
    console = Console()
    chain = make_chain()

    table = Table(title="Agent Registration", show_header=True, header_style="bold magenta")
    table.add_column("Name"); table.add_column("Role"); table.add_column("Address"); table.add_column("Status")

    for name, role, uri in AGENTS:
        try:
            address = chain.allocate_address(role)
        except RuntimeError as e:
            log.error(f"cannot allocate address for {name} ({role}): {e}")
            table.add_row(name, role, "-", f"[red]missing key[/red]")
            continue

        existing = chain.get_agent(address)
        if existing is not None:
            log.info(f"{name} already registered at {address} — skipping")
            table.add_row(name, role, address, "[yellow]already registered[/yellow]")
            continue

        tx = chain.register_agent(address, name, role, uri)
        log.info(f"registered {name} ({role}) at {address} tx={tx}")
        table.add_row(name, role, address, f"[green]registered[/green] {tx[:12]}...")

    console.print(table)


if __name__ == "__main__":
    main()
