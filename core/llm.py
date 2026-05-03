"""OpenRouter LLM client. Uses OpenAI-compatible SDK so billing dashboard works out of the box.

Set LLM_MOCK=true in the environment to bypass OpenRouter entirely and return
deterministic canned responses. Useful for dev/test without burning API credits.
"""
from __future__ import annotations

import json
import os
from typing import Any

from openai import OpenAI

from core.logger import log

_client: OpenAI | None = None


def _get_client() -> OpenAI:
    """Return an OpenAI-compatible client.

    Provider resolution (first match wins):
      1. LLM_API_KEY + LLM_BASE_URL  — any OpenAI-compatible provider
         (e.g. B.AI: https://api.b.ai/v1 ; Groq: https://api.groq.com/openai/v1)
      2. OPENROUTER_API_KEY           — OpenRouter (default)
    """
    global _client
    if _client is not None:
        return _client

    custom_key = os.getenv("LLM_API_KEY")
    custom_url = os.getenv("LLM_BASE_URL")
    if custom_key and custom_url:
        log.info(f"[llm] using custom provider: {custom_url}")
        _client = OpenAI(api_key=custom_key, base_url=custom_url)
        return _client

    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError(
            "No LLM credentials found. Set either:\n"
            "  - LLM_API_KEY + LLM_BASE_URL  (any OpenAI-compatible provider)\n"
            "  - OPENROUTER_API_KEY          (default OpenRouter)\n"
            "Or set LLM_MOCK=true for canned responses."
        )
    _client = OpenAI(
        api_key=key,
        base_url="https://openrouter.ai/api/v1",
        default_headers={
            "HTTP-Referer": "https://github.com/your/arc-agent-marketplace",
            "X-Title": "Arc Agent Marketplace",
        },
    )
    return _client


def chat(
    system: str,
    user: str,
    *,
    agent_name: str = "agent",
    temperature: float = 0.4,
    max_tokens: int = 1024,
    extra_messages: list[dict[str, Any]] | None = None,
) -> str:
    """Single LLM call. Logs prompt + completion + token usage for proof-of-usage."""
    if os.getenv("LLM_MOCK", "false").lower() == "true":
        return _mock_response(system, user, agent_name=agent_name)

    model = os.getenv("LLM_MODEL", "deepseek/deepseek-chat")

    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    if extra_messages:
        messages.extend(extra_messages)
    messages.append({"role": "user", "content": user})

    log.info(f"[{agent_name}] LLM call -> model={model}")
    resp = _get_client().chat.completions.create(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    content = (resp.choices[0].message.content or "").strip()
    usage = resp.usage
    if usage:
        log.info(
            f"[{agent_name}] tokens: prompt={usage.prompt_tokens} "
            f"completion={usage.completion_tokens} total={usage.total_tokens}"
        )
    log.debug(f"[{agent_name}] LLM response: {content[:300]}{'...' if len(content) > 300 else ''}")
    return content


# ---------------------------------------------------------------------------
# Mock responses (LLM_MOCK=true)
# ---------------------------------------------------------------------------
def _mock_response(system: str, user: str, *, agent_name: str) -> str:
    """Return deterministic, schema-valid canned output based on the system prompt.

    Each branch is crafted to satisfy the downstream parser (JSON schema, format
    expectations) so the full end-to-end flow runs offline.
    """
    log.info(f"[{agent_name}] LLM call -> MOCK (no API hit)")

    if "Client Agent" in system:
        spec = {
            "title": "Compare ERC-8004 (Agent Identity) vs ERC-8183 (Job Escrow)",
            "deliverable_format": "markdown bullet list",
            "acceptance_criteria": [
                "Explains ERC-8004 in 1 sentence",
                "Explains ERC-8183 in 1 sentence",
                "Lists at least 3 concrete differences",
                "Notes how the two interact during a job lifecycle",
            ],
            "max_budget_usdc": 5.0,
        }
        return json.dumps(spec)

    if "Worker Agent" in system:
        # The worker is called twice: first for a plan, then for the deliverable.
        if "3-step plan" in user or "plan to satisfy" in user.lower():
            return (
                "1. Read each acceptance criterion and map it to a bullet.\n"
                "2. Draft one bullet per standard plus a diff list.\n"
                "3. Add an interaction note to cover the final criterion."
            )
        return (
            "- **ERC-8004** is a simplified onchain agent identity standard: each "
            "autonomous agent registers a wallet-bound record with name, role, "
            "metadataURI, and a reputation score.\n"
            "- **ERC-8183** is a simplified job-escrow standard: a client locks "
            "USDC, a worker submits a deliverable, a reviewer approves or rejects, "
            "and funds settle atomically.\n"
            "- **Differences:**\n"
            "  1. 8004 manages *who* an agent is; 8183 manages *what work* they do.\n"
            "  2. 8004 writes reputation; 8183 triggers those writes on settlement.\n"
            "  3. 8004 is a registry (one record per agent); 8183 is a ledger "
            "(many jobs).\n"
            "- **Interaction:** On settle, JobEscrow calls "
            "`AgentRegistry.updateReputation` for the worker and reviewer, so the "
            "two standards are composed into a single trustless workflow."
        )

    if "Reviewer Agent" in system:
        review = {
            "criteria_results": [
                {"criterion": "Explains ERC-8004 in 1 sentence",
                 "satisfied": True, "evidence": "First bullet defines it clearly."},
                {"criterion": "Explains ERC-8183 in 1 sentence",
                 "satisfied": True, "evidence": "Second bullet defines it clearly."},
                {"criterion": "Lists at least 3 concrete differences",
                 "satisfied": True, "evidence": "Three numbered diffs provided."},
                {"criterion": "Notes how the two interact during a job lifecycle",
                 "satisfied": True, "evidence": "Interaction paragraph references updateReputation."},
            ],
            "overall_score": 92,
            "approved": True,
            "rationale": "All four acceptance criteria are clearly and concisely satisfied.",
        }
        return json.dumps(review)

    # Fallback for any other caller.
    return "[mock] no canned response for this system prompt"
