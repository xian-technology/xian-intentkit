package xian

import (
	"os"
	"testing"

	"github.com/stretchr/testify/require"

	"github.com/crestalnetwork/intentkit/server/internal/secrettest"
	"github.com/crestalnetwork/intentkit/server/internal/testdb"
	"github.com/crestalnetwork/intentkit/server/internal/xiantest"
	"github.com/crestalnetwork/intentkit/server/tool"
	"github.com/crestalnetwork/intentkit/server/tool/tooltest"
	"github.com/crestalnetwork/intentkit/server/wallets"
)

func TestCatalog(t *testing.T) {
	ts, ok := tool.Get("xian")
	require.True(t, ok)
	require.True(t, ts.Wallet)
	require.Len(t, ts.Tools, 14)
	for _, tl := range ts.Tools {
		require.True(t, tl.TeamOnly)
		require.Contains(t, tl.Info().Required, "wallet_address")
		require.NotContains(t, tl.Info().Parameters, "private_key")
	}
}

func TestBridge(t *testing.T) {
	if os.Getenv("XIAN_BRIDGE") == "" {
		t.Skip("requires Python SDK")
	}
	xiantest.RPC(t, true)
	env := tooltest.Env(t)
	env.DB = testdb.New(t)
	secrettest.Use(t, "test")
	ctx := tooltest.Context(env)
	w, err := wallets.New(env).Create(ctx, "team1", "user1", wallets.CreateInput{Name: "test", Provider: "xian"})
	require.NoError(t, err)
	ts, ok := tool.Get("xian")
	require.True(t, ok)
	var trade *tool.Tool
	for _, tl := range ts.Tools {
		if tl.Name == "xian_dex_trade" {
			trade = tl
		}
	}
	require.NotNil(t, trade)
	args := map[string]any{"wallet_address": *w.XianWalletAddress, "amount": "NaN", "side": "buy", "buy_token": "token", "sell_token": "currency"}
	result, failed, err := tooltest.Call(ctx, trade, args)
	require.NoError(t, err)
	require.True(t, failed)
	require.Contains(t, result, "finite")
	scope := tool.ScopeFrom(ctx)
	scope.IsOwnTeam = false
	_, failed, err = tooltest.Call(ctx, trade, args)
	require.NoError(t, err)
	require.True(t, failed)
	scope.IsOwnTeam = true
	other := "other"
	scope.Agent.TeamID = &other
	result, failed, err = tooltest.Call(ctx, trade, args)
	require.NoError(t, err)
	require.True(t, failed)
	require.Contains(t, result, "wallet")
}
