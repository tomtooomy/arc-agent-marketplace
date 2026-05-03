"""Deploy AgentRegistry + JobEscrow to Arc Testnet.

Uses py-solc-x to compile the Solidity sources in contracts/ directly from
Python, then web3 + the CLIENT_PRIVATE_KEY from .env to deploy.

Usage:
    pip install py-solc-x            # one-time
    python scripts/deploy.py

After deploy:
  1. Addresses are printed AND written back to .env (AGENT_REGISTRY_ADDRESS,
     JOB_ESCROW_ADDRESS).
  2. AgentRegistry.authorizeUpdater(<JobEscrow>) is called automatically so
     the escrow can update reputation.

Requires in .env: ARC_RPC_URL, USDC_ADDRESS, CLIENT_PRIVATE_KEY (funded on Arc).

If py-solc-x is not installed or fails, fall back to Foundry:
    forge create contracts/AgentRegistry.sol:AgentRegistry \\
        --rpc-url $ARC_RPC_URL --private-key $CLIENT_PRIVATE_KEY
    forge create contracts/JobEscrow.sol:JobEscrow \\
        --constructor-args $USDC_ADDRESS $AGENT_REGISTRY_ADDRESS \\
        --rpc-url $ARC_RPC_URL --private-key $CLIENT_PRIVATE_KEY
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv
from rich.console import Console

load_dotenv()

console = Console()
ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = ROOT / "contracts"
ENV_FILE = ROOT / ".env"

SOLC_VERSION = "0.8.24"


def _compile() -> dict:
    try:
        from solcx import compile_standard, install_solc  # type: ignore
    except ImportError as e:
        console.print(
            "[red]py-solc-x is not installed.[/red]\n"
            "Install it with:  [bold]pip install py-solc-x[/bold]"
        )
        raise SystemExit(1) from e

    install_solc(SOLC_VERSION)
    sources = {}
    for sol in sorted(CONTRACTS.glob("*.sol")):
        sources[sol.name] = {"content": sol.read_text(encoding="utf-8")}

    compiled = compile_standard(
        {
            "language": "Solidity",
            "sources": sources,
            "settings": {
                "optimizer": {"enabled": True, "runs": 200},
                "outputSelection": {"*": {"*": ["abi", "evm.bytecode"]}},
            },
        },
        solc_version=SOLC_VERSION,
    )
    return compiled


def _require_env(name: str) -> str:
    v = os.getenv(name)
    if not v:
        console.print(f"[red]{name} missing in .env[/red]")
        raise SystemExit(1)
    return v


def _deploy(w3, acct, abi: list, bytecode: str, *, args: tuple = ()) -> str:
    contract = w3.eth.contract(abi=abi, bytecode=bytecode)
    nonce = w3.eth.get_transaction_count(acct.address)
    tx = contract.constructor(*args).build_transaction({
        "from": acct.address,
        "nonce": nonce,
        "chainId": w3.eth.chain_id,
        "gasPrice": w3.eth.gas_price,
    })
    signed = acct.sign_transaction(tx)
    raw = getattr(signed, "raw_transaction", None) or signed.rawTransaction
    tx_hash = w3.eth.send_raw_transaction(raw)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=180)
    if receipt.status != 1:
        raise RuntimeError(f"deploy tx reverted: {tx_hash.hex()}")
    console.print(
        f"  [green]deployed[/green] @ {receipt.contractAddress} "
        f"(block {receipt.blockNumber}, gas {receipt.gasUsed})"
    )
    return receipt.contractAddress


def _write_env(key: str, value: str) -> None:
    """Update key=value inside .env in place (create if absent)."""
    text = ENV_FILE.read_text(encoding="utf-8") if ENV_FILE.exists() else ""
    pattern = re.compile(rf"^{re.escape(key)}=.*$", re.MULTILINE)
    if pattern.search(text):
        text = pattern.sub(f"{key}={value}", text)
    else:
        text = text.rstrip("\n") + f"\n{key}={value}\n"
    ENV_FILE.write_text(text, encoding="utf-8")


def main() -> None:
    from eth_account import Account
    from web3 import Web3

    rpc = _require_env("ARC_RPC_URL")
    usdc = _require_env("USDC_ADDRESS")
    pk = _require_env("CLIENT_PRIVATE_KEY")

    w3 = Web3(Web3.HTTPProvider(rpc))
    if not w3.is_connected():
        console.print(f"[red]cannot connect to {rpc}[/red]")
        raise SystemExit(1)
    acct = Account.from_key(pk)
    console.print(f"Deployer: [bold]{acct.address}[/bold]  chain_id={w3.eth.chain_id}")
    bal = w3.eth.get_balance(acct.address)
    console.print(f"Balance: {bal / 1e18:.6f} native\n")

    console.print(f"[cyan]Compiling Solidity {SOLC_VERSION}...[/cyan]")
    compiled = _compile()

    reg = compiled["contracts"]["AgentRegistry.sol"]["AgentRegistry"]
    esc = compiled["contracts"]["JobEscrow.sol"]["JobEscrow"]

    console.print("[cyan]Deploying AgentRegistry...[/cyan]")
    registry_addr = _deploy(w3, acct, reg["abi"], reg["evm"]["bytecode"]["object"])

    console.print("[cyan]Deploying JobEscrow...[/cyan]")
    escrow_addr = _deploy(
        w3, acct, esc["abi"], esc["evm"]["bytecode"]["object"],
        args=(Web3.to_checksum_address(usdc), Web3.to_checksum_address(registry_addr)),
    )

    console.print("[cyan]Authorizing JobEscrow as reputation updater...[/cyan]")
    registry = w3.eth.contract(address=registry_addr, abi=reg["abi"])
    fn = registry.functions.authorizeUpdater(escrow_addr)
    tx = fn.build_transaction({
        "from": acct.address,
        "nonce": w3.eth.get_transaction_count(acct.address),
        "chainId": w3.eth.chain_id,
        "gasPrice": w3.eth.gas_price,
    })
    signed = acct.sign_transaction(tx)
    raw = getattr(signed, "raw_transaction", None) or signed.rawTransaction
    h = w3.eth.send_raw_transaction(raw)
    rcpt = w3.eth.wait_for_transaction_receipt(h, timeout=180)
    if rcpt.status != 1:
        raise RuntimeError(f"authorizeUpdater reverted: {h.hex()}")
    console.print(f"  [green]authorized[/green] tx={h.hex()}")

    _write_env("AGENT_REGISTRY_ADDRESS", registry_addr)
    _write_env("JOB_ESCROW_ADDRESS", escrow_addr)

    console.print("\n[bold green]Deployment complete.[/bold green]")
    console.print(f"  AgentRegistry : {registry_addr}")
    console.print(f"  JobEscrow     : {escrow_addr}")
    console.print("\nNext: [bold]python scripts/register_agents.py[/bold]")


if __name__ == "__main__":
    main()
