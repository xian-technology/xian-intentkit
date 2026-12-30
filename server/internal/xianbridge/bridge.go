// Package xianbridge carries wallet credentials over private pipes to the SDK.
package xianbridge

import (
	"bytes"
	"context"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"strings"
	"time"

	"github.com/crestalnetwork/intentkit/server/tool"
)

type Wallet struct {
	Address    string `json:"address,omitempty"`
	Network    string `json:"network_id,omitempty"`
	Chain      string `json:"chain_id,omitempty"`
	Kind       string `json:"kind,omitempty"`
	MasterSeed string `json:"master_seed,omitempty"`
	PrivateKey string `json:"private_key,omitempty"`
}

func validHex(s string) bool {
	if len(s) != 64 || strings.ToLower(s) != s {
		return false
	}
	_, err := hex.DecodeString(s)
	return err == nil
}

func (w Wallet) Valid() bool {
	if w.Kind == "" && w.MasterSeed == "" {
		return validHex(w.PrivateKey)
	}
	return w.Kind == "account-v3" && w.PrivateKey == "" && validHex(w.MasterSeed) && validHex(w.Address) && w.Chain != "" && w.Network != ""
}

func Provision(ctx context.Context, network string) (Wallet, error) {
	var w Wallet
	err := call(ctx, map[string]string{"network": network}, &w, "--provision")
	if err != nil {
		return Wallet{}, err
	}
	if !w.Valid() || w.Network != network || w.Chain == "" || !validHex(w.Address) {
		return Wallet{}, errors.New("invalid Xian SDK wallet")
	}
	return w, nil
}

type Request struct {
	Name          string `json:"name"`
	Network       string `json:"network"`
	WalletAddress string `json:"wallet_address"`
	Wallet        Wallet `json:"wallet_data"`
	Arguments     any    `json:"arguments"`
}

func Invoke(ctx context.Context, r Request) (string, error) {
	if !r.Wallet.Valid() {
		return "", errors.New("invalid Xian wallet")
	}
	var result string
	if err := call(ctx, r, &result); err != nil {
		return "", err
	}
	for _, key := range []string{r.Wallet.PrivateKey, r.Wallet.MasterSeed} {
		if key != "" && strings.Contains(strings.ToLower(result), key) {
			return "", errors.New("invalid Xian SDK response")
		}
	}
	return result, nil
}

// Send the seed on a private stdin pipe. Never log the input or forward Python
// diagnostics (which can include request data) to the agent.
func call(ctx context.Context, r, result any, options ...string) error {
	script := os.Getenv("XIAN_BRIDGE")
	if script == "" {
		return tool.ErrUnavailable
	}
	input, err := json.Marshal(r)
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(ctx, 2*time.Minute)
	defer cancel()
	cmd := exec.CommandContext(ctx, "python3", append([]string{"-I", script}, options...)...)
	cmd.Stdin = bytes.NewReader(input)
	cmd.Env = []string{"REDIS_HOST=localhost", "PYTHON_DOTENV_DISABLED=1", "PATH=" + os.Getenv("PATH")}
	for _, entry := range os.Environ() {
		if strings.HasPrefix(entry, "XIAN_") {
			cmd.Env = append(cmd.Env, entry)
		}
	}
	out, err := cmd.Output()
	if err != nil {
		return errors.New("Xian SDK call failed. Check network settings and transaction status before retrying")
	}
	if json.Unmarshal(out, result) != nil {
		return errors.New("invalid Xian SDK response")
	}
	return nil
}
