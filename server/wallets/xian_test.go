package wallets

import (
	"crypto/ed25519"
	"encoding/hex"
	"encoding/json"
	"testing"

	"github.com/stretchr/testify/require"

	"github.com/crestalnetwork/intentkit/server/internal/secrettest"
	"github.com/crestalnetwork/intentkit/server/internal/xiantest"
	"github.com/crestalnetwork/intentkit/server/secret"
)

func TestXianTeamWallet(t *testing.T) {
	ctx := t.Context()
	m, db, _ := newService(t)
	create := CreateInput{Name: "trading", Provider: "xian"}
	_, err := m.Create(ctx, "team", "me", create)
	require.Error(t, err, "do not persist unencrypted seeds")
	secrettest.Use(t, "k1")
	xiantest.RPC(t, false)
	w, err := m.Create(ctx, "team", "me", create)
	require.NoError(t, err)
	require.Nil(t, w.EVMWalletAddress)
	require.Equal(t, "xian-localnet", w.Network())
	var stored string
	require.NoError(t, db.Raw("SELECT wallet_data FROM team_wallets WHERE id = ?", w.ID).Scan(&stored).Error)
	require.True(t, secret.IsSealed(stored))
	var payload struct {
		Key string `json:"private_key"`
	}
	require.NoError(t, json.Unmarshal([]byte(w.WalletData), &payload))
	seed, err := hex.DecodeString(payload.Key)
	require.NoError(t, err)
	require.Len(t, seed, 32)
	address := hex.EncodeToString(ed25519.NewKeyFromSeed(seed)[32:])
	response, err := json.Marshal(w)
	require.NoError(t, err)
	require.Contains(t, string(response), `"xian_wallet_address":"`+address+`"`)
	require.NotContains(t, string(response), payload.Key)
	prompt, err := PromptSection(ctx, db, "team")
	require.NoError(t, err)
	require.Contains(t, prompt, address)
	evm := "base-mainnet"
	_, err = m.Update(ctx, "team", w.ID, nil, &evm)
	require.Error(t, err)
	create.Name, create.NetworkID = "invalid", evm
	_, err = m.Create(ctx, "team", "me", create)
	require.Error(t, err)
}

func TestXianStrictWallet(t *testing.T) {
	xiantest.RPC(t, true)
	secrettest.Use(t, "k1")
	m, db, _ := newService(t)
	create := CreateInput{Name: "strict", Provider: "xian"}
	w, err := m.Create(t.Context(), "team", "me", create)
	require.NoError(t, err)
	var data map[string]string
	require.NoError(t, json.Unmarshal([]byte(w.WalletData), &data))
	require.Equal(t, "account-v3", data["kind"])
	require.Len(t, data["master_seed"], 64)
	require.NotContains(t, data, "private_key")
	require.Equal(t, *w.XianWalletAddress, data["address"])
	var stored string
	require.NoError(t, db.Raw("SELECT wallet_data FROM team_wallets WHERE id = ?", w.ID).Scan(&stored).Error)
	require.True(t, secret.IsSealed(stored))
	response, err := json.Marshal(w)
	require.NoError(t, err)
	require.NotContains(t, string(response), data["master_seed"])
	t.Setenv("XIAN_LOCALNET_CHAIN_ID", "other")
	create.Name = "wrong-chain"
	_, err = m.Create(t.Context(), "team", "me", create)
	require.Error(t, err)
}
