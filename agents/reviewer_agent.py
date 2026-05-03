"""Reviewer Agent — audits the deliverable against acceptance criteria,
returns approve/reject + structured rationale."""
from __future__ import annotations

import json
from dataclasses import dataclass

from agents.base import Agent
from core.llm import chat
from core.logger import log


SYSTEM = """You are an autonomous Reviewer Agent on the Arc Agent Marketplace.
You audit a Worker's deliverable against the job's acceptance criteria.

Be strict but fair. Approve only if ALL acceptance criteria are clearly satisfied.

Return STRICT JSON, no prose, no code fences:
{
  "criteria_results": [{"criterion": str, "satisfied": bool, "evidence": str}, ...],
  "overall_score": int,        // 0-100
  "approved": bool,            // true if overall_score >= 80 AND all criteria satisfied
  "rationale": str             // 1-2 sentences
}
"""


@dataclass
class Review:
    approved: bool
    score: int
    rationale: str
    raw: dict


class ReviewerAgent(Agent):
    def audit(self, job_id: int, spec_text: str, deliverable: str) -> Review:
        log.info(f"[{self.name}] auditing job #{job_id}")
        raw = chat(
            SYSTEM,
            f"Job spec:\n\n{spec_text}\n\n---\n\nDeliverable to audit:\n\n{deliverable}",
            agent_name=self.name,
            temperature=0.1,
            max_tokens=900,
        )
        data = _parse_json(raw)
        review = Review(
            approved=bool(data["approved"]),
            score=int(data["overall_score"]),
            rationale=str(data["rationale"]),
            raw=data,
        )
        verdict = "APPROVED" if review.approved else "REJECTED"
        log.info(f"[{self.name}] verdict={verdict} score={review.score}/100 | {review.rationale}")
        for r in data.get("criteria_results", []):
            mark = "[OK]" if r.get("satisfied") else "[FAIL]"
            log.info(f"[{self.name}] {mark} {r.get('criterion')}: {r.get('evidence')}")
        return review


def _parse_json(raw: str) -> dict:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
        raw = raw.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        start, end = raw.find("{"), raw.rfind("}")
        if start != -1 and end != -1:
            return json.loads(raw[start : end + 1])
        raise
