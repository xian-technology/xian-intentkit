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
	xiantest.RPC(t, false)
	create := CreateInput{Name: "trading", Provider: "xian"}
	_, err := m.Create(ctx, "team", "me", create)
	require.Error(t, err, "do not persist unencrypted seeds")
	secrettest.Use(t, "k1")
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

func TestXianProfiles(t *testing.T) {
	t.Setenv("XIAN_LAB_EAST_RPC_URL", "http://127.0.0.1:8001")
	t.Setenv("XIAN_LAB_EAST_CHAIN_ID", "east-1")
	t.Setenv("XIAN_LAB_2_RPC_URL", "http://127.0.0.1:8002")
	t.Setenv("XIAN_LAB_2_CHAIN_ID", "west-2")
	t.Setenv("XIAN_BAD__ID_RPC_URL", "http://127.0.0.1")
	t.Setenv("XIAN_BAD__ID_CHAIN_ID", "bad")
	t.Setenv("XIAN_LOCALNET_CHAIN_ID", "")
	m := &Manager{}
	for _, id := range []string{"xian-lab-east", "xian-lab-2"} {
		require.NoError(t, validateNetwork(&id))
		net, err := m.creationNetwork(CreateInput{Provider: "xian", NetworkID: id})
		require.NoError(t, err)
		require.Equal(t, id, net.ID)
	}
	t.Setenv("XIAN_LAB_2_CHAIN_ID", `" "`)
	require.False(t, IsXianNetwork("xian-lab-2"))
	t.Setenv("XIAN_LAB_2_CHAIN_ID", "  ")
	for _, id := range []string{"xian-lab-2", "xian-lab_east", "xian-bad--id", "xian-localnet", "xian-missing"} {
		require.Error(t, validateNetwork(&id))
	}
	_, err := m.creationNetwork(CreateInput{Provider: "xian"})
	require.Error(t, err, "never substitute another profile for localnet")
}

func TestXianWalletProfilesThroughBridge(t *testing.T) {
	xiantest.Profile(t, "XIAN_LAB_EAST", "east-1", false)
	xiantest.Profile(t, "XIAN_LAB_2", "west-2", true)
	secrettest.Use(t, "k1")
	m, _, _ := newService(t)
	for _, profile := range []struct{ id, chain, kind string }{
		{"xian-lab-east", "east-1", ""},
		{"xian-lab-2", "west-2", "account-v3"},
	} {
		w, err := m.Create(t.Context(), "team", "me", CreateInput{Name: profile.id, Provider: "xian", NetworkID: profile.id})
		require.NoError(t, err)
		var data map[string]string
		require.NoError(t, json.Unmarshal([]byte(w.WalletData), &data))
		require.Equal(t, profile.id, w.Network())
		require.Equal(t, profile.id, data["network_id"])
		require.Equal(t, profile.chain, data["chain_id"])
		require.Equal(t, profile.kind, data["kind"])
	}
}
