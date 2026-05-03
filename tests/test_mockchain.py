"""Unit tests for MockChain — full happy-path + rejection-path coverage.

These tests run without a network, without an OpenRouter key, and without any
Solidity compiler. They lock in the ERC-8004/8183 semantics the ArcChain is
expected to mirror.
"""
from __future__ import annotations

import pytest

from core.chain import JobStatus, MockChain


@pytest.fixture
def chain() -> MockChain:
    return MockChain()


def _register(chain: MockChain, role: str, name: str) -> str:
    addr = chain.allocate_address(role)
    chain.register_agent(addr, name, role, f"ipfs://{name}")
    return addr


def test_allocate_and_register(chain: MockChain) -> None:
    addr = _register(chain, "worker", "Bob")
    a = chain.get_agent(addr)
    assert a is not None
    assert a.name == "Bob" and a.role == "worker"
    assert a.reputation == 5000
    assert a.jobs_completed == 0
    assert len(chain.list_agents()) == 1
    assert chain.list_agents(role="worker")[0].address == addr
    assert chain.list_agents(role="client") == []


def test_double_register_rejected(chain: MockChain) -> None:
    addr = _register(chain, "worker", "Bob")
    with pytest.raises(ValueError, match="already registered"):
        chain.register_agent(addr, "Bob", "worker", "")


def test_happy_path_approves_pays_worker(chain: MockChain) -> None:
    client = _register(chain, "client", "Alice")
    worker = _register(chain, "worker", "Bob")
    reviewer = _register(chain, "reviewer", "Dave")

    chain.mint_usdc(client, 10_000_000)  # 10 USDC
    jid, _ = chain.create_job(client, "summarize paper", 10_000_000)
    assert chain.usdc_balance(client) == 0
    assert chain.get_job(jid).status == JobStatus.OPEN

    chain.assign(jid, client, worker, reviewer)
    assert chain.get_job(jid).status == JobStatus.ASSIGNED

    chain.submit(jid, worker, "the summary")
    assert chain.get_job(jid).status == JobStatus.SUBMITTED

    chain.review(jid, reviewer, True)
    job = chain.get_job(jid)
    assert job.status == JobStatus.SETTLED
    assert chain.usdc_balance(worker) == 10_000_000
    assert chain.usdc_balance(client) == 0

    # Reputation: (5000*9 + 10000) / 10 = 5500
    assert chain.get_agent(worker).reputation == 5500
    assert chain.get_agent(reviewer).reputation == 5500
    assert chain.get_agent(worker).jobs_completed == 1


def test_rejection_refunds_client_and_punishes_worker(chain: MockChain) -> None:
    client = _register(chain, "client", "Alice")
    worker = _register(chain, "worker", "Bob")
    reviewer = _register(chain, "reviewer", "Dave")

    chain.mint_usdc(client, 5_000_000)
    jid, _ = chain.create_job(client, "bad job", 5_000_000)
    chain.assign(jid, client, worker, reviewer)
    chain.submit(jid, worker, "garbage")
    chain.review(jid, reviewer, False)

    assert chain.get_job(jid).status == JobStatus.SETTLED
    # Client was refunded.
    assert chain.usdc_balance(client) == 5_000_000
    assert chain.usdc_balance(worker) == 0
    # Worker penalized, reviewer still credited.
    assert chain.get_agent(worker).reputation == 4500   # (5000*9 + 0)/10
    assert chain.get_agent(reviewer).reputation == 5500  # (5000*9 + 10000)/10


def test_create_job_insufficient_balance_reverts(chain: MockChain) -> None:
    client = _register(chain, "client", "Alice")
    with pytest.raises(ValueError, match="insufficient USDC"):
        chain.create_job(client, "spec", 1_000_000)


def test_assign_rejects_wrong_status(chain: MockChain) -> None:
    client = _register(chain, "client", "Alice")
    worker = _register(chain, "worker", "Bob")
    reviewer = _register(chain, "reviewer", "Dave")

    chain.mint_usdc(client, 1_000_000)
    jid, _ = chain.create_job(client, "x", 1_000_000)
    chain.assign(jid, client, worker, reviewer)
    # Second assign must fail because status is no longer OPEN.
    with pytest.raises(AssertionError):
        chain.assign(jid, client, worker, reviewer)


def test_tx_hashes_accumulate(chain: MockChain) -> None:
    client = _register(chain, "client", "Alice")
    worker = _register(chain, "worker", "Bob")
    reviewer = _register(chain, "reviewer", "Dave")

    chain.mint_usdc(client, 2_000_000)
    jid, _ = chain.create_job(client, "x", 2_000_000)
    chain.assign(jid, client, worker, reviewer)
    chain.submit(jid, worker, "done")
    chain.review(jid, reviewer, True)

    hashes = chain.get_job(jid).tx_hashes
    # create + assign + submit + review = 4 tx
    assert len(hashes) == 4
    assert all(h.startswith("0x") for h in hashes)
