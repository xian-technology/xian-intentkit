package wallets

import (
	"context"
	"encoding/json"
	"net/http"
	"os"
	"regexp"
	"slices"
	"strings"

	"github.com/hack-fan/x/xerr"

	"github.com/crestalnetwork/intentkit/server/internal/xianbridge"
	"github.com/crestalnetwork/intentkit/server/models"
	"github.com/crestalnetwork/intentkit/server/secret"
)

// A profile is a pair of deployment settings. Only its stable ID is public.
var xianProfileKey = regexp.MustCompile(`^XIAN_([A-Z0-9]+(_[A-Z0-9]+)*)_RPC_URL$`)

// Match the Python configuration loader for quoted container values.
func hasXianSetting(value string) bool {
	value = strings.ReplaceAll(value, `\n`, "\n")
	if len(value) >= 2 && value[0] == value[len(value)-1] && (value[0] == '"' || value[0] == '\'') {
		value = value[1 : len(value)-1]
	}
	return strings.TrimSpace(value) != ""
}

// XianNetworkIDs lists complete profiles in a stable order.
func XianNetworkIDs() []string {
	ids := []string{}
	for _, entry := range os.Environ() {
		key, rpc, _ := strings.Cut(entry, "=")
		match := xianProfileKey.FindStringSubmatch(key)
		if match == nil || !hasXianSetting(rpc) {
			continue
		}
		if !hasXianSetting(os.Getenv("XIAN_" + match[1] + "_CHAIN_ID")) {
			continue
		}
		ids = append(ids, "xian-"+strings.ToLower(strings.ReplaceAll(match[1], "_", "-")))
	}
	slices.Sort(ids)
	return ids
}

func (m *Manager) creationNetwork(in CreateInput) (*Network, error) {
	id := in.NetworkID
	if in.Provider != models.WalletProviderXian {
		if id == "" {
			id = models.DefaultNetworkID
		}
		return m.Network(id)
	}
	if id == "" {
		// Older clients omitted this field for localnet. Never pick a different profile.
		id = "xian-localnet"
	}
	if !IsXianNetwork(id) {
		return nil, xerr.New(http.StatusBadRequest, "BadNetworkID", "Choose a configured Xian network for this wallet.")
	}
	return &Network{ID: id}, nil
}

func provisionXian(ctx context.Context, w *models.TeamWallet) error {
	if !secret.Enabled() {
		return xerr.New(http.StatusServiceUnavailable, "EncryptionRequired", "Configure ENCRYPTION_KEYS before creating a Xian wallet.")
	}
	wallet, err := xianbridge.Provision(ctx, w.Network())
	if err != nil {
		return xerr.New(http.StatusServiceUnavailable, "XianProvisionFailed", "Cannot create Xian wallet. Check the bridge, configured chain ID and RPC account policy.")
	}
	payload, err := json.Marshal(wallet)
	if err != nil {
		return err
	}
	w.XianWalletAddress = &wallet.Address
	w.WalletData = models.Secret(payload)
	return nil
}

func IsXianNetwork(id string) bool { return slices.Contains(XianNetworkIDs(), id) }
