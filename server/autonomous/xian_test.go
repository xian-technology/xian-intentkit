package autonomous

import (
	"context"
	"encoding/json"
	"testing"
	"time"

	"charm.land/fantasy"
	"github.com/stretchr/testify/require"

	"github.com/crestalnetwork/intentkit/server/internal/fakellm"
	"github.com/crestalnetwork/intentkit/server/internal/testdb"
	"github.com/crestalnetwork/intentkit/server/models"
)

func transferInput(t *testing.T) TaskInput {
	t.Helper()
	t.Setenv("XIAN_LAB_EAST_RPC_URL", "http://127.0.0.1:8001")
	t.Setenv("XIAN_LAB_EAST_CHAIN_ID", "east-1")
	var in TaskInput
	require.NoError(t, json.Unmarshal([]byte(`{"target_agent_id":"a1","prompt":"Describe","xian_event":{"contract":"currency","event":"Transfer","network_id":"xian-lab-east"}}`), &in))
	return in
}

func TestXianEventClaim(t *testing.T) {
	f := newFixture(t)
	ctx := t.Context()
	in := transferInput(t)
	task := f.add(t, in)
	require.Nil(t, task.NextRunTime)
	s := f.scheduler()
	claim := func() []claimedRun {
		runs, err := s.claimDue(ctx, time.Now(), 10, true)
		require.NoError(t, err)
		return runs
	}
	require.Empty(t, claim())
	require.NoError(t, f.db.Exec("UPDATE autonomous_tasks SET xian_pending_prompt='Transfer 123' WHERE id=?", task.ID).Error)
	_, err := Update(ctx, f.env, "t1", task.ID, TaskPatch{Name: new("Renamed"), Prompt: &in.Prompt, TargetAgentID: &in.TargetAgentID})
	require.NoError(t, err)
	runs := claim()
	require.Len(t, runs, 1)
	require.Equal(t, "xian_event", runs[0].exec.Trigger)
	require.Equal(t, "Transfer 123", runs[0].task.Prompt)
	require.Equal(t, "Describe", f.task(t, task.ID).Prompt)
	require.Empty(t, claim())
	in.Cron = "* * * * *"
	_, err = Add(ctx, f.env, "t1", "u1", in)
	require.Error(t, err)
}

// Trigger the real scheduler while its minute timer is idle. Notifications are
// hints, including when a second event arrives while the only slot is busy.
func TestXianWakeAndDrain(t *testing.T) {
	f := newFixture(t)
	rdb := testdb.Redis(t)
	f.env.Redis = rdb
	task := f.add(t, transferInput(t))
	ctx, cancel := context.WithCancel(t.Context())
	release := make(chan struct{})
	fm := &fakellm.Model{Script: func(n int, _ fantasy.Call) []fantasy.StreamPart {
		if n == 0 {
			select {
			case <-release:
			case <-ctx.Done():
			}
		}
		return fakellm.TextParts("ok")
	}}
	s := NewScheduler(f.env, f.withEngine(t, fm))
	s.MaxParallel = 1
	stopped := make(chan error, 1)
	go func() { stopped <- s.Run(ctx) }()
	defer func() {
		cancel()
		require.NoError(t, <-stopped)
		s.Runner.Wait()
	}()
	const channel = "intentkit:xian_event:pending"
	require.Eventually(t, func() bool {
		counts, err := rdb.PubSubNumSub(ctx, channel).Result()
		return err == nil && counts[channel] > 0
	}, 3*time.Second, 10*time.Millisecond)
	enqueue := func(prompt string) {
		t.Helper()
		require.NoError(t, f.db.Exec("UPDATE autonomous_tasks SET xian_pending_prompt=? WHERE id=?", prompt, task.ID).Error)
		for range 2 {
			require.NoError(t, rdb.Publish(ctx, channel, "").Err())
		}
	}
	prompts := []string{`{"event_id":1,"block_height":100}`, `{"event_id":2,"block_height":100}`}
	enqueue(prompts[0])
	require.Eventually(t, func() bool { return len(fm.Calls()) == 1 }, 3*time.Second, 10*time.Millisecond)
	enqueue(prompts[1])
	close(release)
	require.Eventually(t, func() bool {
		var count int64
		return f.db.Model(&models.AutonomousExecution{}).Where("task_id = ? AND status = ?", task.ID, models.ExecutionSuccess).Count(&count).Error == nil && count == 2
	}, 3*time.Second, 10*time.Millisecond)
	require.Nil(t, f.task(t, task.ID).XianPendingPrompt)
	execs := f.executions(t, task.ID)
	calls := fm.Calls()
	require.Len(t, execs, len(prompts))
	require.Len(t, calls, len(prompts))
	for i, prompt := range prompts {
		history, err := ExecutionMessages(ctx, f.db, "t1", task.ID, execs[i].ID)
		require.NoError(t, err)
		require.Len(t, history, 2)
		require.Equal(t, prompt, history[0].Message)
		input := calls[i].Prompt[1].Content[0].(fantasy.TextPart).Text
		require.Contains(t, input, prompt+"\n\n<current_time timezone=\"UTC\"")
		require.Contains(t, input, history[0].CreatedAt.UTC().Format(time.RFC3339)+"</current_time>")
	}
}

func TestXianWakeLeavesCronAndBusyTasksAlone(t *testing.T) {
	f := newFixture(t)
	s := f.scheduler()
	cron := f.add(t, TaskInput{Cron: "*/5 * * * *", Prompt: "scheduled", TargetAgentID: "a1"})
	f.setNextRun(t, cron.ID, nil)
	task := f.add(t, transferInput(t))
	wake := func() []claimedRun {
		t.Helper()
		runs, err := s.claimDue(t.Context(), time.Now(), 10, false)
		require.NoError(t, err)
		return runs
	}
	pending := func(prompt string) {
		t.Helper()
		require.NoError(t, f.db.Exec("UPDATE autonomous_tasks SET xian_pending_prompt=? WHERE id=?", prompt, task.ID).Error)
	}
	pending("first")
	runs := wake()
	require.Len(t, runs, 1)
	require.Equal(t, "first", runs[0].task.Prompt)
	pending("second")
	require.Empty(t, wake())
	require.Equal(t, "second", *f.task(t, task.ID).XianPendingPrompt)
	require.NoError(t, f.db.Exec("UPDATE autonomous_executions SET started_at = now() - interval '31 minutes' WHERE id = ?", runs[0].exec.ID).Error)
	runs = wake()
	require.Len(t, runs, 1)
	require.Equal(t, "second", runs[0].task.Prompt)
	require.Empty(t, wake())
	require.Empty(t, f.executions(t, cron.ID))
	require.Nil(t, f.task(t, cron.ID).NextRunTime)
}

func TestXianIndexedFilters(t *testing.T) {
	event := transferInput(t).XianEvent.Data
	event.Filters = map[string]string{"to": "alice", "from": "bob", "custom": ""}
	require.NoError(t, validateXianEvent(event))
	event.Filters["fourth"] = "ignored"
	require.Error(t, validateXianEvent(event))
	event.Filters = map[string]string{" ": "value"}
	require.Error(t, validateXianEvent(event))
}
