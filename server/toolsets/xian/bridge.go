package xian

import (
	"context"
	"errors"
	"os"

	"github.com/crestalnetwork/intentkit/server/internal/xianbridge"
	"github.com/crestalnetwork/intentkit/server/models"
	"github.com/crestalnetwork/intentkit/server/tool"
	"github.com/crestalnetwork/intentkit/server/wallets"
)

func Available(_ *tool.Env) bool { return os.Getenv("XIAN_BRIDGE") != "" }

func invoke(ctx context.Context, address, name string, args any) (string, error) {
	s := tool.ScopeFrom(ctx)
	if !s.IsOwnTeam {
		return "", wallets.ErrSigningNotAllowed
	}
	var w models.TeamWallet
	err := s.Env.DB.WithContext(ctx).Where("team_id = ? AND wallet_provider = ? AND xian_wallet_address = ?", s.AgentTeamID(), models.WalletProviderXian, address).Take(&w).Error
	if err != nil {
		return "", errors.New("Xian wallet unavailable for this team")
	}
	var wallet xianbridge.Wallet
	if ok, err := w.DecodeWalletData(&wallet); err != nil || !ok {
		return "", errors.New("invalid Xian wallet")
	}
	return xianbridge.Invoke(ctx, xianbridge.Request{Name: name, Network: w.Network(), WalletAddress: address, Wallet: wallet, Arguments: args})
}

// SignPayment signs an x402 challenge only after the SDK checks the buyer's terms.
func SignPayment(ctx context.Context, address string, terms map[string]any) (string, error) {
	return invoke(ctx, address, "sign_x402", terms)
}
