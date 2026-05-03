"""Base class for all agents. Each agent owns:
  - an onchain identity (address registered in AgentRegistry)
  - a role
  - access to the chain client + LLM"""
from __future__ import annotations

from dataclasses import dataclass

from core.chain import ChainClient
from core.logger import log


@dataclass
class Agent:
    name: str
    role: str  # "client" | "worker" | "reviewer"
    chain: ChainClient
    address: str = ""

    def __post_init__(self) -> None:
        if not self.address:
            # MockChain -> random address; ArcChain -> pops next private key for role.
            self.address = self.chain.allocate_address(self.role)

    def register(self, metadata_uri: str = "") -> None:
        tx = self.chain.register_agent(self.address, self.name, self.role, metadata_uri)
        log.info(f"[{self.name}] registered as {self.role} ({self.address[:12]}...) tx={tx[:14]}...")
