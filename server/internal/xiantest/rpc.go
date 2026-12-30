// Package xiantest serves a local account policy for the real Python bridge.
package xiantest

import (
	"encoding/base64"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"strings"
	"sync/atomic"
	"testing"

	"github.com/stretchr/testify/require"
)

// RPC returns a function that publishes the public record of a funded test account.
func RPC(t *testing.T, strict bool) func(string) {
	t.Helper()
	return Profile(t, "XIAN_LOCALNET", "xian-localnet-1", strict)
}

// Profile runs an independent node for one deployment profile.
func Profile(t *testing.T, prefix, chain string, strict bool) func(string) {
	t.Helper()
	if os.Getenv("XIAN_BRIDGE") == "" {
		t.Skip("requires Python SDK")
	}
	var record atomic.Value
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		if r.URL.Path == "/status" {
			fmt.Fprintf(w, `{"result":{"node_info":{"network":%q}}}`, chain)
			return
		}
		path := strings.Trim(r.URL.Query().Get("path"), `"`)
		value := "\x00"
		if path == "/get/_accounts.policy" && strict {
			value = `{"version":2,"transition_chi":4096}`
		}
		if strings.HasPrefix(path, "/get/_accounts.records:") && record.Load() != nil {
			value = record.Load().(string)
		}
		fmt.Fprintf(w, `{"result":{"response":{"value":%q}}}`, base64.StdEncoding.EncodeToString([]byte(value)))
	}))
	t.Cleanup(server.Close)
	t.Setenv(prefix+"_RPC_URL", server.URL)
	t.Setenv(prefix+"_CHAIN_ID", chain)
	return func(data string) {
		cmd := exec.CommandContext(t.Context(), "python3", "-I", "-c", `import json,sys
from xian_py.account import AccountWallet
print(json.dumps(AccountWallet(json.load(sys.stdin)["master_seed"]).public_record))`)
		cmd.Stdin = strings.NewReader(data)
		out, err := cmd.Output()
		require.NoError(t, err)
		record.Store(string(out))
	}
}
