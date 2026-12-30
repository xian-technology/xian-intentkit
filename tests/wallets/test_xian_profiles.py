import json
from decimal import Decimal

import pytest
from pydantic import ValidationError
from xian_py import Wallet

from intentkit.config.config import config
from intentkit.models.agent.core import AgentCore
from intentkit.utils.error import IntentKitAPIError
from intentkit.wallets.xian import get_wallet_provider
from intentkit.wallets.xian_networks import (
    get_supported_xian_network_ids,
    get_xian_network_config,
    get_xian_price_config,
    is_xian_network,
)
from intentkit.wallets.xian_storage import load_wallet, seal_wallet


@pytest.fixture
def profiles(monkeypatch):
    monkeypatch.setenv("XIAN_LAB_EAST_RPC_URL", "http://127.0.0.1:8001")
    monkeypatch.setenv("XIAN_LAB_EAST_CHAIN_ID", "east-1")
    monkeypatch.setenv("XIAN_LAB_EAST_PRICE_STRATEGY", "fixed_usd")
    monkeypatch.setenv("XIAN_LAB_EAST_PRICE_FIXED_USD", "2")
    monkeypatch.setenv("XIAN_LAB_2_RPC_URL", "http://127.0.0.1:8002")
    monkeypatch.setitem(config.secrets, "XIAN_LAB_2_CHAIN_ID", "west-2")
    monkeypatch.setenv("XIAN_LAB_2_PRICE_STRATEGY", "none")


def test_profiles_are_independent(profiles):
    ids = get_supported_xian_network_ids()
    assert {"xian-lab-east", "xian-lab-2"} <= set(ids)
    assert list(ids) == sorted(set(ids))
    assert is_xian_network("xian-lab-east")
    assert AgentCore(model="gpt-4o", network_id="xian-lab-2").network_id == "xian-lab-2"
    east = get_xian_network_config("xian-lab-east")
    west = get_xian_network_config("xian-lab-2")
    assert (east.rpc_url, east.chain_id) == ("http://127.0.0.1:8001", "east-1")
    assert (west.rpc_url, west.chain_id) == ("http://127.0.0.1:8002", "west-2")
    assert get_xian_price_config(east.network_id).fixed_usd == Decimal("2")
    assert get_xian_price_config(west.network_id).strategy == "none"


@pytest.mark.parametrize("network", ["xian-", "xian-a--b", "xian-lab_east", "unknown"])
def test_profile_ids_cannot_alias_another_setting(profiles, network):
    assert not is_xian_network(network)
    with pytest.raises(ValidationError):
        AgentCore(model="gpt-4o", network_id=network)
    with pytest.raises(IntentKitAPIError) as exc:
        get_xian_network_config(network)
    assert exc.value.key == "UnsupportedXianNetwork"


@pytest.mark.parametrize("name", ["localnet", "mainnet", "testnet", "devnet", "lab"])
def test_no_implicit_chain_id(monkeypatch, name):
    prefix = f"XIAN_{name.upper()}"
    monkeypatch.setenv(f"{prefix}_RPC_URL", "http://127.0.0.1:27657")
    monkeypatch.delenv(f"{prefix}_CHAIN_ID", raising=False)
    network = f"xian-{name}"
    assert network not in get_supported_xian_network_ids()
    assert not is_xian_network(network)
    with pytest.raises(IntentKitAPIError, match=f"{prefix}_CHAIN_ID"):
        get_xian_network_config(network)


def test_existing_wallet_keeps_its_profile_and_chain(monkeypatch, profiles):
    monkeypatch.setenv("ENCRYPTION_KEYS", "test:" + "A" * 43 + "=")
    monkeypatch.setenv("XIAN_DEVNET_RPC_URL", "http://127.0.0.1:8003")
    monkeypatch.setenv("XIAN_DEVNET_CHAIN_ID", "original")
    wallet = Wallet()
    data = dict(network_id="xian-devnet", address=wallet.public_key, private_key=wallet.private_key)
    legacy = load_wallet(json.dumps(data))
    sealed = seal_wallet(dict(data, chain_id="original"))
    for backup in [legacy, load_wallet(sealed)]:
        provider = get_wallet_provider(backup)
        assert provider.address == wallet.public_key
        assert provider.network_id == "xian-devnet"
        assert provider.chain_id == "original"
    monkeypatch.setenv("XIAN_DEVNET_CHAIN_ID", "replacement")
    with pytest.raises(ValueError, match="chain mismatch"):
        get_wallet_provider(load_wallet(sealed))
    monkeypatch.delenv("XIAN_DEVNET_RPC_URL")
    with pytest.raises(IntentKitAPIError, match="XIAN_DEVNET_RPC_URL"):
        get_wallet_provider(load_wallet(sealed))


@pytest.mark.asyncio
async def test_agent_schema_lists_configured_profiles(profiles, monkeypatch):
    from intentkit.models.agent import Agent

    monkeypatch.setenv("XIAN_INCOMPLETE_RPC_URL", "http://127.0.0.1:8004")
    monkeypatch.setenv("XIAN_INCOMPLETE_CHAIN_ID", " ")
    properties = (await Agent.get_json_schema())["properties"]
    assert "xian" in properties["wallet_provider"]["enum"]
    networks = properties["network_id"]["enum"]
    assert {"base-mainnet", "xian-lab-east", "xian-lab-2"} <= set(networks)
    assert "xian-incomplete" not in networks


def test_unset_network_and_blank_rpc_are_unavailable(monkeypatch):
    assert not is_xian_network(None)
    monkeypatch.setenv("XIAN_LAB_RPC_URL", "  ")
    monkeypatch.setenv("XIAN_LAB_CHAIN_ID", "lab-1")
    assert "xian-lab" not in get_supported_xian_network_ids()
    with pytest.raises(IntentKitAPIError, match="XIAN_LAB_RPC_URL"):
        get_xian_network_config("xian-lab")
