"""Chain client. Two implementations behind the same interface:

1. MockChain  — in-memory simulation of AgentRegistry + JobEscrow. Default. No wallet needed.
2. ArcChain   — real Web3 client for Arc Testnet (USDC gas, sub-second finality).

Switch via env: USE_REAL_CHAIN=true.
"""
from __future__ import annotations

import json
import os
import secrets
import time
import uuid
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Protocol

from core.logger import log


class JobStatus(IntEnum):
    OPEN = 0
    ASSIGNED = 1
    SUBMITTED = 2
    APPROVED = 3
    REJECTED = 4
    SETTLED = 5


@dataclass
class Agent:
    address: str
    name: str
    role: str
    metadata_uri: str = ""
    jobs_completed: int = 0
    reputation: int = 5000  # bps


@dataclass
class Job:
    id: int
    client: str
    worker: str | None
    reviewer: str | None
    amount: int           # USDC, 6 decimals
    spec: str
    deliverable: str = ""
    status: JobStatus = JobStatus.OPEN
    tx_hashes: list[str] = field(default_factory=list)


class ChainClient(Protocol):
    def allocate_address(self, role: str) -> str: ...
    def register_agent(self, address: str, name: str, role: str, metadata_uri: str = "") -> str: ...
    def get_agent(self, address: str) -> Agent | None: ...
    def list_agents(self, role: str | None = None) -> list[Agent]: ...
    def create_job(self, client: str, spec: str, amount: int) -> tuple[int, str]: ...
    def assign(self, job_id: int, client: str, worker: str, reviewer: str) -> str: ...
    def submit(self, job_id: int, worker: str, deliverable: str) -> str: ...
    def review(self, job_id: int, reviewer: str, approved: bool) -> str: ...
    def get_job(self, job_id: int) -> Job: ...
    def usdc_balance(self, address: str) -> int: ...
    def mint_usdc(self, address: str, amount: int) -> None: ...  # mock convenience


# ---------------------------------------------------------------------------
# Mock implementation
# ---------------------------------------------------------------------------
class MockChain:
    def __init__(self) -> None:
        self.agents: dict[str, Agent] = {}
        self.jobs: dict[int, Job] = {}
        self.balances: dict[str, int] = {}
        self._next_id = 0
        log.info("[chain] MockChain initialized (in-memory)")

    def allocate_address(self, role: str) -> str:
        return "0x" + secrets.token_hex(20)

    def _tx(self, label: str) -> str:
        h = "0x" + uuid.uuid4().hex + uuid.uuid4().hex[:32]
        log.info(f"[chain] tx({label}) -> {h}")
        return h

    def register_agent(self, address: str, name: str, role: str, metadata_uri: str = "") -> str:
        if address in self.agents:
            raise ValueError(f"agent already registered: {address}")
        self.agents[address] = Agent(address=address, name=name, role=role, metadata_uri=metadata_uri)
        return self._tx(f"register {role}:{name}")

    def get_agent(self, address: str) -> Agent | None:
        return self.agents.get(address)

    def list_agents(self, role: str | None = None) -> list[Agent]:
        if role is None:
            return list(self.agents.values())
        return [a for a in self.agents.values() if a.role == role]

    def create_job(self, client: str, spec: str, amount: int) -> tuple[int, str]:
        if self.balances.get(client, 0) < amount:
            raise ValueError(f"insufficient USDC for {client}")
        self.balances[client] -= amount
        self._next_id += 1
        jid = self._next_id
        job = Job(id=jid, client=client, worker=None, reviewer=None, amount=amount, spec=spec)
        tx = self._tx(f"createJob #{jid} amount={amount/1e6} USDC")
        job.tx_hashes.append(tx)
        self.jobs[jid] = job
        return jid, tx

    def assign(self, job_id: int, client: str, worker: str, reviewer: str) -> str:
        job = self.jobs[job_id]
        assert job.client == client and job.status == JobStatus.OPEN
        job.worker, job.reviewer, job.status = worker, reviewer, JobStatus.ASSIGNED
        tx = self._tx(f"assign #{job_id} worker={worker[:10]} reviewer={reviewer[:10]}")
        job.tx_hashes.append(tx)
        return tx

    def submit(self, job_id: int, worker: str, deliverable: str) -> str:
        job = self.jobs[job_id]
        assert job.worker == worker and job.status == JobStatus.ASSIGNED
        job.deliverable = deliverable
        job.status = JobStatus.SUBMITTED
        tx = self._tx(f"submit #{job_id}")
        job.tx_hashes.append(tx)
        return tx

    def review(self, job_id: int, reviewer: str, approved: bool) -> str:
        job = self.jobs[job_id]
        assert job.reviewer == reviewer and job.status == JobStatus.SUBMITTED
        if approved:
            self.balances[job.worker] = self.balances.get(job.worker, 0) + job.amount
            self._update_rep(job.worker, True)
            self._update_rep(job.reviewer, True)
        else:
            self.balances[job.client] = self.balances.get(job.client, 0) + job.amount
            self._update_rep(job.worker, False)
            self._update_rep(job.reviewer, True)
        job.status = JobStatus.SETTLED
        tx = self._tx(f"review #{job_id} approved={approved}")
        job.tx_hashes.append(tx)
        return tx

    def _update_rep(self, address: str, success: bool) -> None:
        a = self.agents[address]
        a.jobs_completed += 1
        score = 10000 if success else 0
        a.reputation = (a.reputation * 9 + score) // 10

    def get_job(self, job_id: int) -> Job:
        return self.jobs[job_id]

    def usdc_balance(self, address: str) -> int:
        return self.balances.get(address, 0)

    def mint_usdc(self, address: str, amount: int) -> None:
        self.balances[address] = self.balances.get(address, 0) + amount
        log.info(f"[chain] mint {amount/1e6} USDC -> {address[:10]}...")


# ---------------------------------------------------------------------------
# Real Arc Testnet implementation
# ---------------------------------------------------------------------------
class ArcChain:
    """Real Arc Testnet client.

    Required env vars:
      ARC_RPC_URL              — JSON-RPC endpoint
      AGENT_REGISTRY_ADDRESS   — deployed AgentRegistry contract
      JOB_ESCROW_ADDRESS       — deployed JobEscrow contract
      USDC_ADDRESS             — USDC token on Arc Testnet
      CLIENT_PRIVATE_KEY       — wallet for client agent
      WORKER_PRIVATE_KEY       — wallet for worker agent
      REVIEWER_PRIVATE_KEY     — wallet for reviewer agent

    Private keys are popped by role via allocate_address(). The first agent with
    role="client" gets CLIENT_PRIVATE_KEY, same for worker/reviewer. For demos
    needing more than one worker/reviewer, use MockChain.
    """

    def __init__(self) -> None:
        from web3 import Web3
        from eth_account import Account

        rpc = _require_env("ARC_RPC_URL")
        self.w3 = Web3(Web3.HTTPProvider(rpc))
        if not self.w3.is_connected():
            raise RuntimeError(f"cannot connect to Arc RPC at {rpc}")
        log.info(f"[chain] ArcChain connected: chain_id={self.w3.eth.chain_id}")

        from core.abi import AGENT_REGISTRY_ABI, ERC20_ABI, JOB_ESCROW_ABI

        self.registry = self.w3.eth.contract(
            address=Web3.to_checksum_address(_require_env("AGENT_REGISTRY_ADDRESS")),
            abi=AGENT_REGISTRY_ABI,
        )
        self.escrow = self.w3.eth.contract(
            address=Web3.to_checksum_address(_require_env("JOB_ESCROW_ADDRESS")),
            abi=JOB_ESCROW_ABI,
        )
        self.usdc = self.w3.eth.contract(
            address=Web3.to_checksum_address(_require_env("USDC_ADDRESS")),
            abi=ERC20_ABI,
        )

        # Map role -> [LocalAccount, ...] queue. Popped on allocate_address().
        self._available: dict[str, list] = {
            "client":   self._keys_from_env("CLIENT_PRIVATE_KEY"),
            "worker":   self._keys_from_env("WORKER_PRIVATE_KEY"),
            "reviewer": self._keys_from_env("REVIEWER_PRIVATE_KEY"),
        }
        # Map address -> LocalAccount for signing.
        self._signers: dict[str, object] = {}
        # Mirror of getJob results so main.py's summary keeps working unchanged.
        self._jobs: dict[int, Job] = {}

        self._Account = Account
        self._Web3 = Web3

    @staticmethod
    def _keys_from_env(var: str) -> list:
        from eth_account import Account
        raw = os.getenv(var, "").strip()
        if not raw:
            return []
        # allow comma-separated for multiple wallets of same role
        return [Account.from_key(k.strip()) for k in raw.split(",") if k.strip()]

    # -- address allocation --------------------------------------------------
    def allocate_address(self, role: str) -> str:
        queue = self._available.get(role, [])
        if not queue:
            raise RuntimeError(
                f"ArcChain: no private key available for role={role!r}. "
                f"Set CLIENT/WORKER/REVIEWER_PRIVATE_KEY in .env."
            )
        acct = queue.pop(0)
        addr = acct.address
        self._signers[addr] = acct
        return addr

    # -- tx helpers ----------------------------------------------------------
    def _send(self, fn, sender: str, *, value: int = 0) -> str:
        acct = self._signers.get(sender)
        if acct is None:
            raise RuntimeError(f"no signer for address {sender}")
        nonce = self.w3.eth.get_transaction_count(sender)
        tx = fn.build_transaction({
            "from": sender,
            "nonce": nonce,
            "value": value,
            "chainId": self.w3.eth.chain_id,
        })
        # Let the node estimate gas price if EIP-1559 fields missing.
        if "maxFeePerGas" not in tx and "gasPrice" not in tx:
            tx["gasPrice"] = self.w3.eth.gas_price
        signed = acct.sign_transaction(tx)
        raw = getattr(signed, "raw_transaction", None) or signed.rawTransaction  # web3 v6/v7 compat
        h = self.w3.eth.send_raw_transaction(raw)
        receipt = self.w3.eth.wait_for_transaction_receipt(h, timeout=120)
        if receipt.status != 1:
            raise RuntimeError(f"tx reverted: {h.hex()}")
        tx_hex = h.hex()
        log.info(f"[chain] tx mined block={receipt.blockNumber} gas={receipt.gasUsed} -> {tx_hex}")
        return tx_hex

    # -- registry ------------------------------------------------------------
    def register_agent(self, address: str, name: str, role: str, metadata_uri: str = "") -> str:
        fn = self.registry.functions.register(name, role, metadata_uri)
        return self._send(fn, address)

    def get_agent(self, address: str) -> Agent | None:
        try:
            owner, nm, rl, uri, jobs_done, rep, exists = self.registry.functions.getAgent(
                self._Web3.to_checksum_address(address)
            ).call()
        except Exception:
            return None
        if not exists:
            return None
        return Agent(
            address=owner, name=nm, role=rl, metadata_uri=uri,
            jobs_completed=int(jobs_done), reputation=int(rep),
        )

    def list_agents(self, role: str | None = None) -> list[Agent]:
        total = int(self.registry.functions.totalAgents().call())
        out: list[Agent] = []
        for i in range(total):
            addr = self.registry.functions.agentList(i).call()
            a = self.get_agent(addr)
            if a is None:
                continue
            if role is None or a.role == role:
                out.append(a)
        return out

    # -- escrow --------------------------------------------------------------
    def create_job(self, client: str, spec: str, amount: int) -> tuple[int, str]:
        # Client must approve USDC first.
        approve_fn = self.usdc.functions.approve(self.escrow.address, amount)
        self._send(approve_fn, client)

        create_fn = self.escrow.functions.createJob(spec, amount)
        tx_hex = self._send(create_fn, client)
        jid = int(self.escrow.functions.nextJobId().call())
        self._cache_job(jid, tx_hex)
        return jid, tx_hex

    def assign(self, job_id: int, client: str, worker: str, reviewer: str) -> str:
        fn = self.escrow.functions.assign(job_id, worker, reviewer)
        tx = self._send(fn, client)
        self._cache_job(job_id, tx)
        return tx

    def submit(self, job_id: int, worker: str, deliverable: str) -> str:
        fn = self.escrow.functions.submit(job_id, deliverable)
        tx = self._send(fn, worker)
        self._cache_job(job_id, tx)
        return tx

    def review(self, job_id: int, reviewer: str, approved: bool) -> str:
        fn = self.escrow.functions.review(job_id, approved)
        tx = self._send(fn, reviewer)
        self._cache_job(job_id, tx)
        return tx

    def _cache_job(self, job_id: int, tx_hex: str) -> None:
        (jid, client, worker, reviewer, amount, spec, deliverable, status_u8, _created) = \
            self.escrow.functions.getJob(job_id).call()
        prev_tx = self._jobs[job_id].tx_hashes if job_id in self._jobs else []
        self._jobs[job_id] = Job(
            id=int(jid),
            client=client,
            worker=worker if int("0x" + "0" * 40, 16) != int(worker, 16) else None,
            reviewer=reviewer if int("0x" + "0" * 40, 16) != int(reviewer, 16) else None,
            amount=int(amount),
            spec=spec,
            deliverable=deliverable,
            status=JobStatus(int(status_u8)),
            tx_hashes=[*prev_tx, tx_hex],
        )

    def get_job(self, job_id: int) -> Job:
        if job_id not in self._jobs:
            self._cache_job(job_id, "")
        return self._jobs[job_id]

    def usdc_balance(self, address: str) -> int:
        return int(
            self.usdc.functions.balanceOf(self._Web3.to_checksum_address(address)).call()
        )

    def mint_usdc(self, address: str, amount: int) -> None:
        raise RuntimeError(
            "mint_usdc is not available on real chain. Use the Circle faucet: "
            "https://faucet.circle.com (select Arc Testnet)."
        )


def _require_env(name: str) -> str:
    v = os.getenv(name)
    if not v:
        raise RuntimeError(f"{name} missing in environment / .env")
    return v


def make_chain() -> ChainClient:
    if os.getenv("USE_REAL_CHAIN", "false").lower() == "true":
        return ArcChain()  # type: ignore[return-value]
    return MockChain()
