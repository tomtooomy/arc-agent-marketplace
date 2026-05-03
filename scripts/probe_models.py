"""Probe the available LLM models on the configured provider."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv()

import core.llm as m

MODELS = ["kimi-k2.5", "glm-5", "minimax-m2.5", "gpt-5.4-mini", "gpt-5-mini"]


def main() -> None:
    for model in MODELS:
        os.environ["LLM_MODEL"] = model
        m._client = None
        try:
            r = m.chat(
                'Return STRICT JSON: {"ok": true}',
                "now",
                agent_name="probe",
                max_tokens=60,
                temperature=0,
            )
            status = "OK" if r else "EMPTY"
            print(f"{model:20s} {status:6s} len={len(r):3d} -> {r[:80]!r}")
        except Exception as e:  # noqa: BLE001
            print(f"{model:20s} ERR    {type(e).__name__}: {str(e)[:120]}")


if __name__ == "__main__":
    main()
