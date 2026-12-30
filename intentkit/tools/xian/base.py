from __future__ import annotations

from langchain_core.tools.base import ToolException
from pydantic import PrivateAttr

from intentkit.tools.base import IntentKitTool
from intentkit.wallets import get_wallet_provider
from intentkit.wallets.xian import XianWalletProvider
from intentkit.wallets.xian_networks import (
    XianNetworkConfig,
    get_xian_network_config,
    is_xian_network,
)


class XianBaseTool(IntentKitTool):
    """Base class for Xian wallet and contract tools."""

    category: str = "xian"

    _provider: XianWalletProvider | None = PrivateAttr(default=None)

    def for_wallet(self, provider: XianWalletProvider) -> "XianBaseTool":
        """Bind one v4 invocation without modifying the shared tool."""
        bound = self.model_copy()
        bound._provider = provider
        return bound

    def get_agent_network_id(self) -> str | None:
        if self._provider is not None:
            return self._provider.network_id
        return self.get_context().agent.network_id

    def ensure_xian_provider(self) -> None:
        agent = self.get_context().agent
        if agent.wallet_provider != "xian":
            raise ToolException("This tool is only available when wallet_provider is 'xian'.")
        if not is_xian_network(agent.network_id):
            raise ToolException("This tool requires a configured Xian network profile.")

    def get_xian_network_config(self) -> XianNetworkConfig:
        network_id = self.get_agent_network_id()
        if not network_id:
            raise ToolException("Agent network_id is not configured.")
        try:
            return get_xian_network_config(network_id)
        except Exception as exc:
            raise ToolException(str(exc)) from exc

    async def get_xian_provider(self) -> XianWalletProvider:
        if self._provider is not None:
            return self._provider
        self.ensure_xian_provider()
        provider = await get_wallet_provider(self.get_context().agent)
        if not isinstance(provider, XianWalletProvider):
            raise ToolException("Resolved wallet provider is not a Xian wallet.")
        return provider
