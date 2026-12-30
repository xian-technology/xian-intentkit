package x402

import (
	"net/http"
	"net/http/httptest"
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

func TestXianPayment(t *testing.T) {
	ts, _ := tool.Get("x402")
	var payXian *tool.Tool
	for _, tl := range ts.Tools {
		if tl.Name == "x402_pay_xian" {
			payXian = tl
		}
	}
	require.NotNil(t, payXian)
	require.True(t, payXian.TeamOnly)
	if os.Getenv("XIAN_BRIDGE") == "" {
		t.Skip("requires Python SDK")
	}
	publish := xiantest.RPC(t, true)
	env := tooltest.Env(t)
	env.DB = testdb.New(t)
	secrettest.Use(t, "test")
	ctx := tooltest.Context(env)
	w, err := wallets.New(env).Create(ctx, "team1", "user1", wallets.CreateInput{Name: "test", Provider: "xian"})
	require.NoError(t, err)
	publish(string(w.WalletData))
	seller := httptest.NewServer(http.HandlerFunc(func(rw http.ResponseWriter, r *http.Request) {
		header := r.Header.Get("Payment-Signature")
		if header == "" {
			rw.Header().Set("Payment-Required", v2Required(map[string]any{"asset": "currency", "amount": "0.001", "payTo": "seller", "resource": "http://" + r.Host + "/data", "network": "xian:xian-localnet-1"}))
			rw.WriteHeader(402)
			return
		}
		signed := decodeHeaderJSON(header)
		if signed["payer"] != *w.XianWalletAddress || signed["amount"] != "0.001" || signed["accountProof"] == nil {
			rw.WriteHeader(403)
			return
		}
		rw.Header().Set("Payment-Response", b64(map[string]any{"success": true, "transaction": "test-tx"}))
		_, _ = rw.Write([]byte("paid data"))
	}))
	defer seller.Close()
	result, failed, err := tooltest.Call(ctx, payXian, map[string]any{"wallet_address": *w.XianWalletAddress, "url": seller.URL + "/data", "max_amount": "0.001", "asset": "currency", "pay_to": "seller", "method": "GET"})
	require.NoError(t, err)
	require.False(t, failed, result)
	require.Contains(t, result, "paid data")
	rows, err := listOrders(ctx, env.DB, "agent1", 10)
	require.NoError(t, err)
	require.Contains(t, formatOrders(rows), "0.001 currency")
}
