from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal, cast

from xian_py import IndexedTransaction, Xian, XianAsync
from xian_py import Wallet as XianSignerWallet
from xian_py.account import AccountWallet
from xian_py.hybrid import HybridWallet, committed_policy_version
from xian_py.x402 import XianX402PaymentPayload, XianX402PaymentRequirement, sign_xian_x402_payment

from intentkit.wallets.xian_networks import (
    XianNetworkConfig,
    get_xian_network_config,
)


class XianWalletProvider:
    """A network-bound active signer. Recovery material stays outside the provider."""

    def __init__(
        self,
        *,
        private_key: str | None = None,
        signer: HybridWallet | None = None,
        network_config: XianNetworkConfig,
    ) -> None:
        if (signer is None) == (private_key is None):
            raise ValueError("Expected one Xian wallet credential.")
        if signer is not None and signer.chain_id != network_config.chain_id:
            raise ValueError("Xian wallet chain mismatch.")
        self._wallet = signer if signer is not None else XianSignerWallet(private_key=private_key)
        self._network_config = network_config

    @property
    def address(self) -> str:
        address = self._wallet.public_key
        if not isinstance(address, str):
            raise ValueError("Invalid Xian wallet address.")
        return address

    @property
    def network_id(self) -> str:
        return self._network_config.network_id

    @property
    def chain_id(self) -> str:
        return self._network_config.chain_id

    @property
    def rpc_url(self) -> str:
        return self._network_config.rpc_url

    @property
    def native_token_symbol(self) -> str:
        return self._network_config.native_token_symbol

    @property
    def wallet(self) -> XianSignerWallet | HybridWallet:
        return self._wallet

    def get_address(self) -> str:
        return self.address

    async def get_balance(
        self,
        *,
        token: str = "currency",
        address: str | None = None,
    ) -> Any:
        async with self._client() as client:
            return await client.get_balance(
                address=address or self.address,
                contract=token,
            )

    async def _check_sender(self, client: XianAsync) -> None:
        if await client.get_chain_id() != self.chain_id:
            raise ValueError("Xian RPC chain mismatch.")
        if not isinstance(self.wallet, HybridWallet):
            policy = await client.get_state("_accounts", "policy")
            if policy is not None and committed_policy_version(policy) == 2:
                raise ValueError(
                    "This Ed25519 address cannot spend on a strict chain. "
                    "Do not fund it. Keep the existing backup and use a new hybrid wallet."
                )

    async def sign_payment(self, requirement: XianX402PaymentRequirement) -> XianX402PaymentPayload:
        signer = self.wallet
        if not isinstance(signer, HybridWallet):
            raise ValueError("Xian payments require a hybrid wallet.")
        async with self._client() as client:
            await self._check_sender(client)
            record = await client.get_state("_accounts", "records", self.address)
            if record is None:
                raise ValueError(
                    "Send one regular transfer to open this account before paying with x402."
                )
            if not isinstance(record, dict):
                raise ValueError("Invalid Xian account record.")
            signer.for_record(record)
            nonce = await client.get_state(requirement.asset, "permit_nonces", self.address)
        if nonce is None:
            nonce = 0
        if type(nonce) is not int or nonce < 0:
            raise ValueError("Invalid Xian permit nonce.")
        return sign_xian_x402_payment(requirement, signer, permit_nonce=nonce)

    async def transfer(
        self,
        *,
        token: str,
        to_address: str,
        amount: int | float | str | Decimal,
        mode: Literal["async", "checktx", "commit"] | None = None,
        wait_for_tx: bool | None = None,
        timeout_seconds: float | None = None,
        poll_interval_seconds: float | None = None,
        stamps: int | None = None,
    ) -> Any:
        async with self._client() as client:
            await self._check_sender(client)
            return await client.send(
                amount=amount,
                to_address=to_address,
                token=token,
                chi=stamps,
                mode=mode,
                wait_for_tx=wait_for_tx,
                timeout_seconds=timeout_seconds,
                poll_interval_seconds=poll_interval_seconds,
            )

    async def approve(
        self,
        *,
        token: str,
        spender: str,
        amount: int | float | str | Decimal,
        mode: Literal["async", "checktx", "commit"] | None = None,
        wait_for_tx: bool | None = None,
        timeout_seconds: float | None = None,
        poll_interval_seconds: float | None = None,
        stamps: int | None = None,
    ) -> Any:
        async with self._client() as client:
            await self._check_sender(client)
            return await client.approve(
                contract=spender,
                token=token,
                amount=amount,
                chi=stamps,
                mode=mode,
                wait_for_tx=wait_for_tx,
                timeout_seconds=timeout_seconds,
                poll_interval_seconds=poll_interval_seconds,
            )

    async def get_allowance(
        self,
        *,
        token: str,
        spender: str,
        owner: str | None = None,
    ) -> Any:
        async with self._client() as client:
            return await client.token(token).allowance(spender, owner=owner)

    async def simulate_contract(
        self,
        contract: str,
        function: str,
        kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        async with self._client() as client:
            return await client.simulate(contract, function, kwargs)

    async def call_contract(
        self,
        contract: str,
        function: str,
        kwargs: dict[str, Any],
    ) -> Any:
        async with self._client() as client:
            return await client.call(contract, function, kwargs)

    async def send_contract_transaction(
        self,
        *,
        contract: str,
        function: str,
        kwargs: dict[str, Any],
        stamps: int | None = None,
        nonce: int | None = None,
        mode: Literal["async", "checktx", "commit"] | None = None,
        wait_for_tx: bool | None = None,
        timeout_seconds: float | None = None,
        poll_interval_seconds: float | None = None,
    ) -> Any:
        async with self._client() as client:
            await self._check_sender(client)
            return await client.send_tx(
                contract=contract,
                function=function,
                kwargs=kwargs,
                chi=stamps,
                nonce=nonce,
                chain_id=self.chain_id,
                mode=mode,
                wait_for_tx=wait_for_tx,
                timeout_seconds=timeout_seconds,
                poll_interval_seconds=poll_interval_seconds,
            )

    async def get_state(
        self,
        contract: str,
        variable: str,
        *keys: str,
    ) -> Any:
        async with self._client() as client:
            return await client.get_state(contract, variable, *keys)

    async def get_contract_source(self, contract: str) -> str | None:
        async with self._client() as client:
            return await client.get_contract_source(contract)

    async def get_contract_ir(self, contract: str) -> str | None:
        async with self._client() as client:
            return await client.get_contract_ir(contract)

    async def get_transaction(self, tx_hash: str) -> Any:
        async with self._client() as client:
            return await client.get_tx(tx_hash)

    async def get_events_for_transaction(self, tx_hash: str) -> list[Any]:
        async with self._client() as client:
            return await client.get_events_for_tx(tx_hash)

    async def wait_for_transaction_receipt(
        self,
        tx_hash: str,
        *,
        timeout_seconds: float | None = None,
        poll_interval_seconds: float | None = None,
    ) -> Any:
        async with self._client() as client:
            return await client.wait_for_tx(
                tx_hash,
                timeout_seconds=timeout_seconds,
                poll_interval_seconds=poll_interval_seconds,
            )

    async def list_events(
        self,
        *,
        contract: str,
        event: str,
        limit: int = 100,
        offset: int = 0,
        after_id: int | None = None,
    ) -> list[Any]:
        async with self._client() as client:
            return await client.list_events(
                contract,
                event,
                limit=limit,
                offset=offset,
                after_id=after_id,
            )

    async def get_node_status(self) -> Any:
        async with self._client() as client:
            return await client.get_node_status()

    async def get_bds_status(self) -> Any:
        async with self._client() as client:
            return await client.get_bds_status()

    async def get_indexed_transaction(self, tx_hash: str) -> Any:
        async with self._client() as client:
            indexed_tx = await client.get_indexed_tx(tx_hash)
        if (
            indexed_tx is not None
            and indexed_tx.tx_hash is None
            and isinstance(indexed_tx.raw.get("hash"), str)
        ):
            return IndexedTransaction.from_dict(
                {
                    **indexed_tx.raw,
                    "tx_hash": indexed_tx.raw["hash"],
                }
            )
        return indexed_tx

    def _client(self) -> XianAsync:
        return XianAsync(
            self.rpc_url,
            chain_id=self.chain_id,
            # SDK 0.9 accepts HybridWallet via for_network but annotates only Wallet.
            wallet=cast(XianSignerWallet, self._wallet),
        )


def create_xian_wallet(network_id: str) -> dict[str, str]:
    """Provision against the selected chain. Never guess a policy on RPC failure."""
    network = get_xian_network_config(network_id)
    with Xian(network.rpc_url, chain_id=network.chain_id) as client:
        if client.get_chain_id() != network.chain_id:
            raise ValueError("Xian RPC chain mismatch.")
        policy = client.get_state("_accounts", "policy")
    if policy is not None and committed_policy_version(policy) == 2:
        account = AccountWallet.generate()
        address = account.public_key
        credential = {"kind": "account-v3", "master_seed": account.master_seed}
    else:
        legacy = XianSignerWallet()
        address = legacy.public_key
        credential = {"private_key": legacy.private_key}
    return {
        "address": address,
        "public_key": address,
        **credential,
        "network_id": network.network_id,
        "chain_id": network.chain_id,
        "provider": "xian",
    }


def _restore_account(data: dict[str, Any], chain_id: str) -> HybridWallet:
    if data.get("kind") != "account-v3" or "private_key" in data:
        raise ValueError("Invalid hybrid Xian wallet backup.")
    if not data.get("address") or not data.get("chain_id") or not data.get("master_seed"):
        raise ValueError("Incomplete hybrid Xian wallet backup.")
    return AccountWallet(data["master_seed"]).on_chain(chain_id)


def get_wallet_provider(xian_wallet_data: dict[str, Any]) -> XianWalletProvider:
    data = xian_wallet_data
    network = get_xian_network_config(data["network_id"])
    if data.get("chain_id", network.chain_id) != network.chain_id:
        raise ValueError("Stored Xian wallet chain mismatch.")
    if "master_seed" in data or "kind" in data:
        signer = _restore_account(data, network.chain_id)
        provider = XianWalletProvider(signer=signer, network_config=network)
    else:
        if not data.get("private_key"):
            raise ValueError("Missing Xian wallet credential.")
        provider = XianWalletProvider(private_key=data["private_key"], network_config=network)
    for field in ("address", "public_key"):
        if data.get(field, provider.address) != provider.address:
            raise ValueError("Xian wallet address mismatch.")
    return provider


def get_wallet_signer(xian_wallet_data: dict[str, Any]) -> XianSignerWallet | HybridWallet:
    return get_wallet_provider(xian_wallet_data).wallet


__all__ = [
    "XianWalletProvider",
    "create_xian_wallet",
    "get_wallet_provider",
    "get_wallet_signer",
]
