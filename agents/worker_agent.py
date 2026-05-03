"""Worker Agent — reads a job spec, performs the work via LLM reasoning, submits a deliverable."""
from __future__ import annotations

from agents.base import Agent
from core.llm import chat
from core.logger import log


SYSTEM = """You are an autonomous Worker Agent on the Arc Agent Marketplace.
You receive a job specification with a title, a required deliverable format, and acceptance criteria.
You produce the deliverable so it satisfies EVERY acceptance criterion.

Rules:
- Match the deliverable_format exactly.
- Be concrete, factual, and concise.
- If the job asks for a list, return a clean list. If it asks for JSON, return valid JSON only.
- Do NOT add disclaimers, apologies, or meta-commentary.
"""


class WorkerAgent(Agent):
    def execute(self, job_id: int, spec_text: str) -> str:
        log.info(f"[{self.name}] starting job #{job_id}")
        # Step 1: plan
        plan = chat(
            SYSTEM,
            f"Job spec:\n\n{spec_text}\n\nFirst, write a 3-step plan to satisfy ALL acceptance criteria. "
            f"Numbered list, max 80 words.",
            agent_name=self.name,
            temperature=0.3,
            max_tokens=300,
        )
        log.info(f"[{self.name}] plan:\n{plan}")

        # Step 2: produce deliverable
        deliverable = chat(
            SYSTEM,
            f"Job spec:\n\n{spec_text}\n\nYour plan:\n{plan}\n\nNow produce the FINAL deliverable. "
            f"Output ONLY the deliverable content, nothing else.",
            agent_name=self.name,
            temperature=0.5,
            max_tokens=1200,
        )
        log.info(f"[{self.name}] submitting deliverable for job #{job_id} ({len(deliverable)} chars)")
        return deliverable
