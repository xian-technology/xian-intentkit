"""Adapter for the Go server's team-scoped wallets."""

from typing import Any

from xian_py.x402 import (
    DEFAULT_SETTLEMENT_CONTRACT,
    XianX402PaymentExpectation,
)

from intentkit.tools.xian import XIAN_TOOLS
from intentkit.wallets.xian import XianWalletProvider, get_wallet_provider


def catalog() -> list[dict[str, Any]]:
    """Generate the schema embedded in the Go tool registry."""
    return [
        {
            "name": name,
            "description": tool.description,
            "parameters": tool.get_input_schema().model_json_schema(),
        }
        for name, tool in XIAN_TOOLS.items()
    ]


async def invoke(request: dict[str, Any]) -> str:
    data = request.get("wallet_data")
    if data is None:
        data = {"private_key": request["private_key"]}
    if data.get("network_id", request["network"]) != request["network"]:
        raise ValueError("Xian wallet network mismatch")
    provider = get_wallet_provider({**data, "network_id": request["network"]})
    if provider.address != request["wallet_address"]:
        raise ValueError("Xian wallet address mismatch")
    if request["name"] == "sign_x402":
        return await sign_payment(provider, request["arguments"])
    tool = XIAN_TOOLS.get(request["name"])
    if tool is None:
        raise ValueError("Unknown Xian tool")
    return await tool.for_wallet(provider).ainvoke(request["arguments"])


async def sign_payment(provider: XianWalletProvider, args: dict[str, Any]) -> str:
    expected = XianX402PaymentExpectation(
        chain_id=provider.chain_id,
        settlement_contract=DEFAULT_SETTLEMENT_CONTRACT,
        asset=args["asset"],
        max_amount=args["max_amount"],
        pay_to=args["pay_to"],
    )
    requirement = expected.select(args["challenge"])
    if requirement.resource != args["resource"]:
        raise ValueError("Unexpected Xian payment resource")
    return (await provider.sign_payment(requirement)).to_header()
