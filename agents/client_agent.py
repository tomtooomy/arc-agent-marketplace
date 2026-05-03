"""Client Agent — drafts a job spec from a high-level goal, picks a worker + reviewer
based on onchain reputation, and funds the escrow."""
from __future__ import annotations

import json
from dataclasses import dataclass

from agents.base import Agent
from core.chain import Agent as OnchainAgent
from core.llm import chat
from core.logger import log


SYSTEM = """You are an autonomous Client Agent on the Arc Agent Marketplace.
You convert a human's high-level goal into a precise, machine-verifiable job specification
that a Worker Agent can execute and a Reviewer Agent can audit.

Always return STRICT JSON with this schema:
{
  "title": str,
  "deliverable_format": str,        // e.g. "markdown bullet list", "JSON object", "essay"
  "acceptance_criteria": [str, ...], // 3-5 concrete, checkable items
  "max_budget_usdc": number          // a fair price between 1 and 20 USDC
}
No prose. No code fences. JSON only."""


@dataclass
class JobSpec:
    title: str
    deliverable_format: str
    acceptance_criteria: list[str]
    max_budget_usdc: float

    def to_text(self) -> str:
        ac = "\n".join(f"- {c}" for c in self.acceptance_criteria)
        return (
            f"# {self.title}\n\n"
            f"**Deliverable format:** {self.deliverable_format}\n\n"
            f"**Acceptance criteria:**\n{ac}\n\n"
            f"**Max budget:** {self.max_budget_usdc} USDC"
        )


class ClientAgent(Agent):
    def draft_spec(self, goal: str) -> JobSpec:
        log.info(f"[{self.name}] drafting job spec for goal: {goal!r}")
        raw = chat(SYSTEM, f"Goal: {goal}", agent_name=self.name, temperature=0.3)
        data = _parse_json(raw)
        spec = JobSpec(
            title=data["title"],
            deliverable_format=data["deliverable_format"],
            acceptance_criteria=list(data["acceptance_criteria"]),
            max_budget_usdc=float(data["max_budget_usdc"]),
        )
        log.info(f"[{self.name}] drafted: {spec.title} | budget={spec.max_budget_usdc} USDC")
        return spec

    def pick_best(self, candidates: list[OnchainAgent]) -> OnchainAgent:
        """Rank candidates by reputation; tiebreak by jobs_completed."""
        if not candidates:
            raise RuntimeError("no candidates available")
        ranked = sorted(candidates, key=lambda a: (a.reputation, a.jobs_completed), reverse=True)
        choice = ranked[0]
        log.info(
            f"[{self.name}] selected {choice.role}: {choice.name} "
            f"(rep={choice.reputation/100:.1f}%, jobs={choice.jobs_completed})"
        )
        return choice

    def post_and_fund(self, spec: JobSpec) -> int:
        amount = int(spec.max_budget_usdc * 1_000_000)
        # ensure balance (mock convenience)
        if hasattr(self.chain, "mint_usdc") and self.chain.usdc_balance(self.address) < amount:
            self.chain.mint_usdc(self.address, amount)
        jid, tx = self.chain.create_job(self.address, spec.to_text(), amount)
        log.info(f"[{self.name}] posted job #{jid} funded {spec.max_budget_usdc} USDC tx={tx[:14]}...")
        return jid


def _parse_json(raw: str) -> dict:
    raw = raw.strip()
    if raw.startswith("```"):
        # strip code fences if model added them
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
        raw = raw.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        # last-resort: extract the outermost {...}
        start, end = raw.find("{"), raw.rfind("}")
        if start != -1 and end != -1:
            return json.loads(raw[start : end + 1])
        raise
