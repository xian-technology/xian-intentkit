from __future__ import annotations

from decimal import Decimal
from typing import override

from langchain_core.tools import ArgsSchema
from langchain_core.tools.base import ToolException
from xian_py.hybrid import HybridWallet

from intentkit.tools.base import NoArgsSchema
from intentkit.tools.xian.base import XianBaseTool
from intentkit.tools.xian.utils import format_xian_amount
from intentkit.wallets.xian_price import get_xian_net_worth


class XianGetWalletDetails(XianBaseTool):
    name: str = "xian_get_wallet_details"
    description: str = (
        "Get the connected Xian wallet address, configured network, chain ID, "
        "RPC endpoint, and native XIAN balance."
    )
    args_schema: ArgsSchema | None = NoArgsSchema

    @override
    async def _arun(self) -> str:
        try:
            provider = await self.get_xian_provider()
            network = self.get_xian_network_config()
            balance = await provider.get_balance(token="currency")
            worth = await get_xian_net_worth(network.network_id, Decimal(str(balance)))
            valuation = f" ({worth} USD)" if worth != "0" else ""
            account = (
                "Hybrid"
                if isinstance(provider.wallet, HybridWallet)
                else "Ed25519. Do not fund this address on a strict (policy v2) network."
            )
            return (
                f"Xian wallet address: {provider.address}\n"
                f"Account: {account}\n"
                f"Network: {network.display_name} ({network.network_id})\n"
                f"Chain ID: {network.chain_id}\n"
                f"RPC URL: {network.rpc_url}\n"
                f"Balance: {format_xian_amount(balance)} {provider.native_token_symbol}{valuation}"
            )
        except ToolException:
            raise
        except Exception as exc:
            raise ToolException(f"Error getting Xian wallet details: {exc}") from exc
