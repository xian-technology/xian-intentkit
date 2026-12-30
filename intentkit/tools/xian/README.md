# Xian Tools

This toolset integrates the current `xian-tech-py` SDK into IntentKit
for Xian-native agents.

## Requirements

- Agent `wallet_provider` must be `"xian"`.
- Agent `network_id` must match a configured Xian profile.

## Environment

Each profile requires an RPC URL and an explicit chain ID. For example,
these settings use two nodes on loopback. Replace `<your-devnet-chain-id>`
with the chain ID reported by the second node.

```dotenv
XIAN_LOCALNET_RPC_URL=http://127.0.0.1:27657
XIAN_LOCALNET_CHAIN_ID=xian-localnet-1
XIAN_DEVNET_RPC_URL=http://127.0.0.1:28657
XIAN_DEVNET_CHAIN_ID=<your-devnet-chain-id>
```

Select `xian-localnet` or `xian-devnet` when creating a wallet or event
task. You can choose your own profile IDs. Start with `xian-` and use
lowercase letters, digits and single hyphens. Uppercase the ID and replace
hyphens with underscores to get the settings prefix.

Keep the same profile ID and chain ID for existing wallets. Supply any
previously implicit values before restarting services. The v4 endpoint
`GET /metadata/xian-networks` lists configured IDs without exposing RPC URLs.

## USD Pricing Configuration

Xian USD pricing is deployment-configurable. `xian-intentkit` does not hardcode
live-network token metadata into core asset logic.

Global defaults:

- `XIAN_PRICE_STRATEGY=none|fixed_usd|solana_jupiter`
- `XIAN_PRICE_FIXED_USD`
- `XIAN_PRICE_SOLANA_MINT`
- `XIAN_PRICE_MARKET_URL`

Override any global setting by replacing `XIAN_` with the profile prefix
and an underscore. For example, `XIAN_DEVNET_PRICE_STRATEGY` applies
only to `xian-devnet`.

Example for a live Xian-based deployment that prices the native asset using a
bridged Solana token via Jupiter:

```bash
XIAN_MAINNET_PRICE_STRATEGY=solana_jupiter
XIAN_MAINNET_PRICE_SOLANA_MINT=<solana-mint-address>
XIAN_MAINNET_PRICE_MARKET_URL=<optional-market-url>
```

If no pricing strategy is configured, Xian balances are still returned but USD
net worth remains `0`.

## What It Covers

- wallet details and token balances
- transfers and approvals
- contract state reads and read-only function calls
- writable contract transactions
- DEX quote and trade helpers for the current Xian DEX
- transaction inspection, transaction-scoped indexed events, and indexed event
  listing
- node and BDS status checks

## Current DEX Coverage

The Xian toolset includes dedicated tools for the current Xian DEX:

- `xian_dex_quote`
- `xian_dex_trade`

These tools are intentionally narrow:

- they target the current `con_dex`, `con_pairs`, and `con_dex_helper`
  contracts
- they focus on single-pair quote and helper-based buy/sell execution
- they do not replace the generic contract tools for advanced routing or custom
  DEX integrations

For autonomous Xian trading agents, the recommended posture is:

1. use a node with BDS enabled so indexed events are available
2. configure an autonomous task with `trigger_type="xian_event"` and an exact
   `xian_event={contract,event,...}` source
3. let the Xian event trigger service wake immediately from node websocket
   activity and confirm against indexed events before execution
4. quote with `xian_dex_quote`
5. execute with `xian_dex_trade`
6. verify the confirmed transaction and its emitted indexed events with
   `xian_get_transaction` and `xian_get_events_for_tx` before any side effect
   such as posting to social media

The trigger model is intentionally hybrid:

- node websocket traffic is used for low-latency wake-ups
- indexed BDS events and Redis cursors are used as the source of truth
- a periodic indexed sync loop remains enabled so BDS lag or websocket
  reconnects do not cause missed triggers

```mermaid
flowchart LR
  Node["Xian node websocket"] --> Wakeup["Low-latency wake-up"]
  BDS["Indexed BDS events"] --> Confirm["Source-of-truth confirmation"]
  Redis["Redis cursor"] --> Confirm
  Wakeup --> Trigger["Xian event trigger"]
  Confirm --> Trigger
  Trigger --> Agent["IntentKit agent"]
  Agent --> Quote["xian_dex_quote"]
  Agent --> Trade["xian_dex_trade"]
  Trade --> Verify["xian_get_transaction and events"]
  Verify --> SideEffect["Social or channel side effect"]
```

## Workflow Test Harnesses

There are now two workflow harnesses for the exact Xian agent pattern:

### Deterministic Harness

This keeps the IntentKit trigger and tool path fully deterministic:

1. a Xian indexed event wakes the autonomous trigger path
2. the agent checks a `price_change_pct` threshold
3. the agent executes `xian_dex_trade` to sell `currency`
4. the agent posts to Telegram
5. the agent posts to X

It uses:

- the real `XianEventTriggerService`
- the real `xian_dex_trade` tool
- the real `telegram_send_message` tool
- the real `twitter_post_tweet` tool

It intentionally mocks only:

- the indexed Xian event feed
- the DEX wallet/provider transport
- the Telegram/X delivery endpoints

Run it with:

```bash
cd /Users/endogen/Projekte/xian/xian-intentkit
uv run python scripts/test_xian_trade_social_workflow.py --threshold-pct 3.0
```

The script returns a JSON summary showing:

- which indexed event IDs caused action
- the DEX helper trade call that was submitted
- the captured Telegram payload
- the captured X payload
- the final Redis cursor

The default test feed contains two events:

- event `1` with `price_change_pct=1.5` should be ignored
- event `2` with `price_change_pct=6.4` should trigger the workflow

The matching pytest coverage is:

```bash
cd /Users/endogen/Projekte/xian/xian-intentkit
REDIS_HOST=localhost uv run pytest -q \
  tests/tools/test_telegram.py \
  tests/tools/test_twitter.py \
  tests/core/test_xian_event_triggers.py \
  tests/core/test_xian_trade_social_workflow.py
```

### Live Localnet Harness

This is the real end-to-end path:

1. deploy a real localnet DEX pack
2. seed a real pair with liquidity
3. create a real IntentKit agent through the local HTTP API
4. configure a real `xian_event` autonomous trigger on `con_pairs.Sync`
5. trigger a real price move on-chain
6. let IntentKit react by executing a real `xian_dex_trade`
7. verify the resulting on-chain tx/events
8. send a real Telegram message and a real X post

It uses the real local API, real autonomous worker, real indexed events, and
real social credentials. It does **not** mock the Xian trigger path or the
social delivery path.

Required env vars in all modes:

- `INTENTKIT_E2E_TELEGRAM_BOT_TOKEN`
- `INTENTKIT_E2E_TELEGRAM_CHAT_ID`

X posting modes:

- `linked_account`
  - no per-run X access-token env vars are required
  - the runner creates a normal agent, asks IntentKit for `/auth/twitter`, and
    waits until that agent has a linked X account through the existing OAuth
    flow
  - set `INTENTKIT_E2E_TWITTER_AUTH_MODE=linked_account`
  - also set `INTENTKIT_E2E_TWITTER_REDIRECT_URI` or `INTENTKIT_E2E_APP_URL`
- `self_key`
  - set `INTENTKIT_E2E_TWITTER_AUTH_MODE=self_key`
  - requires:
    - `INTENTKIT_E2E_TWITTER_CONSUMER_KEY`
    - `INTENTKIT_E2E_TWITTER_CONSUMER_SECRET`
    - `INTENTKIT_E2E_TWITTER_ACCESS_TOKEN`
    - `INTENTKIT_E2E_TWITTER_ACCESS_TOKEN_SECRET`

Common optional overrides:

- `INTENTKIT_E2E_API_URL`
- `INTENTKIT_E2E_TWITTER_AUTH_MODE`
- `INTENTKIT_E2E_TWITTER_REDIRECT_URI`
- `INTENTKIT_E2E_APP_URL`
- `INTENTKIT_E2E_MODEL`
- `INTENTKIT_E2E_THRESHOLD_PCT`
- `INTENTKIT_E2E_TRIGGER_SELL_AMOUNT`
- `INTENTKIT_E2E_AGENT_SELL_AMOUNT`

Run it with:

```bash
cd /Users/endogen/Projekte/xian/xian-intentkit
uv run python scripts/test_xian_trade_social_live.py --allow-live-posts
```

For linked-account mode, add `--open-auth-url` if you want the script to open
the IntentKit X authorization URL in your default browser automatically.

The script prints a JSON summary including:

- deployed DEX contract names
- the trigger trade tx hash
- the agent trade tx hash
- the observed tool call sequence
- the on-chain events emitted by the agent trade
