from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from intentkit.config.config import config
from intentkit.config.xian import (
    XianNetworkConfig,
    get_supported_xian_network_ids,
    get_xian_network_config,
    is_xian_network,
    xian_profile_prefix,
)
from intentkit.utils.error import IntentKitAPIError


@dataclass(frozen=True)
class XianPriceConfig:
    """Deployment-specific USD pricing configuration for a Xian network."""

    network_id: str
    strategy: Literal["none", "fixed_usd", "solana_jupiter"] = "none"
    fixed_usd: Decimal | None = None
    solana_mint: str | None = None
    market_url: str | None = None


def _load_xian_setting(
    *,
    env_prefix: str,
    suffix: str,
    default: str | None = None,
) -> str | None:
    network_key = f"{env_prefix}_{suffix}"
    global_key = f"XIAN_{suffix}"
    return config.load(network_key, config.load(global_key, default))


def get_xian_price_config(network_id: str) -> XianPriceConfig:
    normalized = (network_id or "").strip().lower()
    env_prefix = xian_profile_prefix(normalized)

    raw_strategy = _load_xian_setting(
        env_prefix=env_prefix,
        suffix="PRICE_STRATEGY",
        default="none",
    )
    strategy = (raw_strategy or "none").strip().lower()
    if strategy not in {"none", "fixed_usd", "solana_jupiter"}:
        raise IntentKitAPIError(
            500,
            "InvalidXianPriceStrategy",
            "Invalid Xian price strategy "
            f"'{raw_strategy}' for {normalized}. "
            "Supported strategies: none, fixed_usd, solana_jupiter.",
        )

    fixed_usd_raw = _load_xian_setting(
        env_prefix=env_prefix,
        suffix="PRICE_FIXED_USD",
    )
    fixed_usd: Decimal | None = None
    if fixed_usd_raw is not None:
        try:
            fixed_usd = Decimal(fixed_usd_raw)
        except Exception as exc:
            raise IntentKitAPIError(
                500,
                "InvalidXianFixedUsdPrice",
                f"Invalid fixed USD price '{fixed_usd_raw}' for {normalized}.",
            ) from exc

    solana_mint = _load_xian_setting(
        env_prefix=env_prefix,
        suffix="PRICE_SOLANA_MINT",
    )
    market_url = _load_xian_setting(
        env_prefix=env_prefix,
        suffix="PRICE_MARKET_URL",
    )

    if strategy == "fixed_usd" and fixed_usd is None:
        raise IntentKitAPIError(
            500,
            "MissingXianFixedUsdPrice",
            f"Set {env_prefix}_PRICE_FIXED_USD or XIAN_PRICE_FIXED_USD for {normalized}.",
        )
    if strategy == "solana_jupiter" and not solana_mint:
        raise IntentKitAPIError(
            500,
            "MissingXianSolanaMint",
            f"Set {env_prefix}_PRICE_SOLANA_MINT or XIAN_PRICE_SOLANA_MINT for {normalized}.",
        )

    return XianPriceConfig(
        network_id=normalized,
        strategy=strategy,
        fixed_usd=fixed_usd,
        solana_mint=solana_mint,
        market_url=market_url,
    )


__all__ = [
    "XianNetworkConfig",
    "XianPriceConfig",
    "get_supported_xian_network_ids",
    "get_xian_network_config",
    "get_xian_price_config",
    "is_xian_network",
]
