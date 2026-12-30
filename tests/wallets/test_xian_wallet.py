import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from xian_py import IndexedTransaction

from intentkit.utils.error import IntentKitAPIError
from intentkit.wallets import (
    get_wallet_provider as get_unified_wallet_provider,
)
from intentkit.wallets import (
    get_wallet_signer as get_unified_wallet_signer,
)
from intentkit.wallets.xian import (
    create_xian_wallet,
    get_wallet_provider,
)
from intentkit.wallets.xian_networks import get_xian_network_config, get_xian_price_config


def _mock_xian_env(monkeypatch) -> None:
    def _load(key: str, default: str | None = None) -> str | None:
        mapping = {
            "XIAN_LOCALNET_RPC_URL": "http://127.0.0.1:27657",
            "XIAN_LOCALNET_CHAIN_ID": "xian-localnet-1",
        }
        return mapping.get(key, default)

    monkeypatch.setattr("intentkit.wallets.xian_networks.config.load", _load)
    from unittest.mock import MagicMock

    rpc = MagicMock()
    rpc.return_value.__enter__.return_value.get_chain_id.return_value = "xian-localnet-1"
    rpc.return_value.__enter__.return_value.get_state.return_value = None
    monkeypatch.setattr("intentkit.wallets.xian.Xian", rpc)


def test_devnet_requires_rpc_url(monkeypatch):
    settings = {"XIAN_DEVNET_CHAIN_ID": "custom-devnet"}
    monkeypatch.setattr("intentkit.wallets.xian_networks.config.load", settings.get)

    with pytest.raises(IntentKitAPIError, match="XIAN_DEVNET_RPC_URL") as exc:
        get_xian_network_config("xian-devnet")
    assert exc.value.key == "XianRpcUrlNotConfigured"


@pytest.mark.parametrize("chain_id", [None, "", "   "])
def test_devnet_requires_chain_id_before_wallet_creation(monkeypatch, chain_id):
    settings = {"XIAN_DEVNET_RPC_URL": "http://127.0.0.1:27657"}
    if chain_id is not None:
        settings["XIAN_DEVNET_CHAIN_ID"] = chain_id
    monkeypatch.setattr("intentkit.wallets.xian_networks.config.load", settings.get)

    with patch("intentkit.wallets.xian.Xian") as rpc:
        with pytest.raises(IntentKitAPIError, match="XIAN_DEVNET_CHAIN_ID") as exc:
            create_xian_wallet("xian-devnet")
        rpc.assert_not_called()
    assert exc.value.key == "XianChainIdNotConfigured"
    assert exc.value.status_code == 500


def test_devnet_uses_configured_chain_id(monkeypatch):
    settings = {
        "XIAN_DEVNET_RPC_URL": "http://127.0.0.1:27657",
        "XIAN_DEVNET_CHAIN_ID": "custom-devnet",
    }
    monkeypatch.setattr("intentkit.wallets.xian_networks.config.load", settings.get)

    assert get_xian_network_config("xian-devnet").chain_id == "custom-devnet"


def test_localnet_defaults_without_configuration(monkeypatch):
    monkeypatch.setattr("intentkit.wallets.xian_networks.config.load", {}.get)

    network = get_xian_network_config("xian-localnet")
    assert network.chain_id == "xian-localnet-1"
    assert network.rpc_url == "http://127.0.0.1:27657"


def test_create_xian_wallet(monkeypatch):
    _mock_xian_env(monkeypatch)

    wallet = create_xian_wallet("xian-localnet")

    assert wallet["network_id"] == "xian-localnet"
    assert wallet["chain_id"] == "xian-localnet-1"
    assert wallet["provider"] == "xian"
    assert len(wallet["address"]) == 64
    assert len(wallet["private_key"]) == 64


def test_get_xian_price_config_prefers_network_override(monkeypatch):
    def _load(key: str, default: str | None = None) -> str | None:
        mapping = {
            "XIAN_PRICE_STRATEGY": "none",
            "XIAN_MAINNET_PRICE_STRATEGY": "solana_jupiter",
            "XIAN_MAINNET_PRICE_SOLANA_MINT": "Mint123",
            "XIAN_MAINNET_PRICE_MARKET_URL": "https://raydium.io/swap",
        }
        return mapping.get(key, default)

    monkeypatch.setattr("intentkit.wallets.xian_networks.config.load", _load)

    price_config = get_xian_price_config("xian-mainnet")

    assert price_config.strategy == "solana_jupiter"
    assert price_config.solana_mint == "Mint123"
    assert price_config.market_url == "https://raydium.io/swap"


@pytest.mark.asyncio
async def test_xian_wallet_provider_get_balance(monkeypatch):
    _mock_xian_env(monkeypatch)
    wallet_data = create_xian_wallet("xian-localnet")
    provider = get_wallet_provider(wallet_data)

    with patch("intentkit.wallets.xian.XianAsync") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.get_balance = AsyncMock(return_value=123)
        mock_client_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client_cls.return_value.__aexit__ = AsyncMock(return_value=None)

        balance = await provider.get_balance(token="currency")

    assert balance == 123
    mock_client.get_balance.assert_awaited_once_with(
        address=provider.address,
        contract="currency",
    )


@pytest.mark.asyncio
async def test_xian_wallet_provider_maps_stamps_to_chi(monkeypatch):
    _mock_xian_env(monkeypatch)
    wallet_data = create_xian_wallet("xian-localnet")
    provider = get_wallet_provider(wallet_data)

    with patch("intentkit.wallets.xian.XianAsync") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.get_chain_id.return_value = "xian-localnet-1"
        mock_client.get_state.return_value = None
        mock_client.send = AsyncMock(return_value=SimpleNamespace(tx_hash="send-123"))
        mock_client.approve = AsyncMock(return_value=SimpleNamespace(tx_hash="approve-123"))
        mock_client.send_tx = AsyncMock(return_value=SimpleNamespace(tx_hash="tx-123"))
        mock_client_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client_cls.return_value.__aexit__ = AsyncMock(return_value=None)

        await provider.transfer(
            token="currency",
            to_address="recipient",
            amount="1.5",
            stamps=111,
        )
        await provider.approve(
            token="currency",
            spender="con_dex_helper",
            amount="2.5",
            stamps=222,
        )
        await provider.send_contract_transaction(
            contract="con_dex_helper",
            function="sell",
            kwargs={"amount": "3.5"},
            stamps=333,
        )

    assert mock_client.send.await_args.kwargs["chi"] == 111
    assert mock_client.approve.await_args.kwargs["chi"] == 222
    assert mock_client.send_tx.await_args.kwargs["chi"] == 333


@pytest.mark.asyncio
async def test_xian_wallet_provider_normalizes_indexed_tx_hash(monkeypatch):
    _mock_xian_env(monkeypatch)
    wallet_data = create_xian_wallet("xian-localnet")
    provider = get_wallet_provider(wallet_data)
    raw_indexed_tx = {
        "hash": "ABC123",
        "block_height": 10,
        "sender": provider.address,
        "nonce": 1,
        "contract": "currency",
        "function": "transfer",
        "success": True,
        "stamps_used": 42,
    }

    with patch("intentkit.wallets.xian.XianAsync") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.get_indexed_tx = AsyncMock(
            return_value=IndexedTransaction.from_dict(raw_indexed_tx)
        )
        mock_client_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client_cls.return_value.__aexit__ = AsyncMock(return_value=None)

        indexed_tx = await provider.get_indexed_transaction("ABC123")

    assert indexed_tx is not None
    assert indexed_tx.tx_hash == "ABC123"
    assert indexed_tx.raw["hash"] == "ABC123"


@pytest.mark.asyncio
async def test_unified_xian_wallet_provider(monkeypatch):
    _mock_xian_env(monkeypatch)
    wallet_data = create_xian_wallet("xian-localnet")
    agent = SimpleNamespace(
        id="agent-xian",
        wallet_provider="xian",
        network_id="xian-localnet",
    )
    agent_data = SimpleNamespace(
        xian_wallet_address=wallet_data["address"], xian_wallet_data=json.dumps(wallet_data)
    )
    expected_provider = get_wallet_provider(wallet_data)

    with (
        patch(
            "intentkit.models.agent_data.AgentData.get",
            new=AsyncMock(return_value=agent_data),
        ),
        patch(
            "intentkit.wallets.get_xian_wallet_provider",
            return_value=expected_provider,
        ) as mock_get_provider,
    ):
        provider = await get_unified_wallet_provider(agent)

    assert provider is expected_provider
    mock_get_provider.assert_called_once()


@pytest.mark.asyncio
async def test_unified_xian_wallet_signer(monkeypatch):
    _mock_xian_env(monkeypatch)
    wallet_data = create_xian_wallet("xian-localnet")
    agent = SimpleNamespace(
        id="agent-xian",
        wallet_provider="xian",
        network_id="xian-localnet",
    )
    agent_data = SimpleNamespace(
        xian_wallet_address=wallet_data["address"], xian_wallet_data=json.dumps(wallet_data)
    )

    with patch(
        "intentkit.models.agent_data.AgentData.get",
        new=AsyncMock(return_value=agent_data),
    ):
        signer = await get_unified_wallet_signer(agent)

    assert signer.public_key == wallet_data["address"]
    assert signer.private_key == wallet_data["private_key"]


def test_strict_wallet_round_trip_and_chain_binding(monkeypatch):
    from xian_py.hybrid import HybridWallet

    from intentkit.wallets.xian import get_wallet_signer

    _mock_xian_env(monkeypatch)
    with patch("intentkit.wallets.xian.Xian") as rpc:
        client = rpc.return_value.__enter__.return_value
        client.get_chain_id.return_value = "xian-localnet-1"
        client.get_state.return_value = {"version": 2, "transition_chi": 4096}
        data = create_xian_wallet("xian-localnet")
        assert "private_key" not in data
        signer = get_wallet_signer(json.loads(json.dumps(data)))
        assert isinstance(signer, HybridWallet)
        assert signer.opens and signer.public_key == data["address"]
        restored = get_wallet_provider(data).wallet
        assert isinstance(restored, HybridWallet)
        assert signer.public_record == restored.public_record
        with pytest.raises(ValueError, match="chain"):
            get_wallet_signer(dict(data, chain_id="other"))
        with pytest.raises(ValueError, match="address"):
            get_wallet_provider(dict(data, address="00" * 32))
        with pytest.raises(ValueError):
            get_wallet_provider(dict(data, private_key="00" * 32))
        client.get_state.return_value = {"version": 9}
        with pytest.raises(ValueError):
            create_xian_wallet("xian-localnet")
        client.get_state.side_effect = TimeoutError
        with pytest.raises(TimeoutError):
            create_xian_wallet("xian-localnet")
        client.get_chain_id.return_value = "other"
        with pytest.raises(ValueError, match="chain"):
            create_xian_wallet("xian-localnet")


def test_declined_transfer_is_not_rendered_as_submitted():
    from intentkit.tools.xian.utils import render_submission

    with pytest.raises(ValueError, match="Hybrid authorization required"):
        render_submission(
            "Submitted",
            SimpleNamespace(admission="rejected", message="Hybrid authorization required"),
        )


@pytest.mark.asyncio
async def test_existing_wallet_can_read_but_cannot_spend_on_strict_chain(monkeypatch):
    _mock_xian_env(monkeypatch)
    legacy = create_xian_wallet("xian-localnet")
    provider = get_wallet_provider(legacy)
    with patch("intentkit.wallets.xian.XianAsync") as client_type:
        client = AsyncMock()
        client_type.return_value.__aenter__.return_value = client
        client.get_balance.return_value = 100
        client.get_chain_id.return_value = provider.chain_id
        client.get_state.return_value = {"version": 2, "transition_chi": 4096}
        assert await provider.get_balance() == 100
        with pytest.raises(ValueError, match="Do not fund"):
            await provider.transfer(token="currency", to_address="a" * 64, amount="1.5")
        with pytest.raises(ValueError, match="Do not fund"):
            await provider.approve(token="currency", spender="con_app", amount="1")
        with pytest.raises(ValueError, match="Do not fund"):
            await provider.send_contract_transaction(contract="con_app", function="buy", kwargs={})
        client.send.assert_not_awaited()
        client.approve.assert_not_awaited()
        client.send_tx.assert_not_awaited()
        assert provider.address == legacy["address"]


def test_wallet_backup_requires_key_and_survives_rotation(monkeypatch):
    import base64
    import secrets

    from cryptography.exceptions import InvalidTag

    from intentkit.wallets.xian_storage import load_wallet, seal_wallet

    old = "old:" + base64.b64encode(secrets.token_bytes(32)).decode()
    new = "new:" + base64.b64encode(secrets.token_bytes(32)).decode()
    data = {"kind": "account-v3", "master_seed": secrets.token_hex(32)}
    with pytest.raises(ValueError, match="encrypted"):
        load_wallet(json.dumps(data))
    monkeypatch.setenv("ENCRYPTION_KEYS", "")
    with pytest.raises(ValueError, match="ENCRYPTION_KEYS"):
        seal_wallet(data)
    monkeypatch.setenv("ENCRYPTION_KEYS", old)
    sealed = seal_wallet(data)
    assert data["master_seed"] not in sealed
    monkeypatch.setenv("ENCRYPTION_KEYS", new + "," + old)
    assert load_wallet(sealed) == data
    assert seal_wallet(data).startswith("enc:v1:new:")
    with pytest.raises(InvalidTag):
        load_wallet(sealed.replace(":old:", ":new:"))
    monkeypatch.setenv("ENCRYPTION_KEYS", new)
    with pytest.raises(ValueError, match="Missing encryption key"):
        load_wallet(sealed)
