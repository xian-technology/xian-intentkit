"""Stable Xian profile identifiers used by stored agents and deployment settings."""

import os
import re
from dataclasses import dataclass

from intentkit.config.config import config
from intentkit.utils.error import IntentKitAPIError

XIAN_NETWORK_PATTERN = r"^xian-[a-z0-9]+(?:-[a-z0-9]+)*$"


@dataclass(frozen=True)
class XianNetworkConfig:
    """Runtime configuration for a supported Xian network."""

    network_id: str
    display_name: str
    rpc_url: str
    chain_id: str
    native_token_symbol: str = "XIAN"


def xian_profile_prefix(network_id: str) -> str:
    if not re.fullmatch(XIAN_NETWORK_PATTERN, network_id):
        raise IntentKitAPIError(
            400, "UnsupportedXianNetwork", f"Invalid Xian network ID '{network_id}'."
        )
    return network_id.upper().replace("-", "_")


def get_supported_xian_network_ids() -> tuple[str, ...]:
    """Discover complete profiles without exposing RPC URLs or credentials."""
    candidates = {
        key.removesuffix("_RPC_URL").lower().replace("_", "-")
        for key in os.environ.keys() | config.secrets.keys()
        if re.fullmatch(r"XIAN_.+_RPC_URL", key)
    }
    return tuple(sorted(filter(is_xian_network, candidates)))


def is_xian_network(network_id: object) -> bool:
    if not isinstance(network_id, str):
        return False
    try:
        get_xian_network_config(network_id)
    except IntentKitAPIError:
        return False
    return True


def get_xian_network_config(network_id: str) -> XianNetworkConfig:
    normalized = (network_id or "").strip().lower()
    prefix = xian_profile_prefix(normalized)
    rpc_env = f"{prefix}_RPC_URL"
    chain_env = f"{prefix}_CHAIN_ID"

    rpc_url = (config.load(rpc_env) or "").strip()
    if not rpc_url:
        raise IntentKitAPIError(
            500,
            "XianRpcUrlNotConfigured",
            f"RPC URL is not configured for {normalized}. Set {rpc_env}.",
        )

    chain_id = (config.load(chain_env) or "").strip()
    if not chain_id:
        raise IntentKitAPIError(
            500,
            "XianChainIdNotConfigured",
            f"Chain ID is not configured for {normalized}. Set {chain_env}.",
        )

    return XianNetworkConfig(
        network_id=normalized,
        display_name=normalized.replace("-", " ").title(),
        rpc_url=rpc_url,
        chain_id=chain_id,
    )
