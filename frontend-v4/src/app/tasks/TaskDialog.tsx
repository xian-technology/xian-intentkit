import { useState } from "react";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { AutonomousTask } from "@/lib/api";
import { useXianNetworks } from "@/hooks/use-xian-networks";
import { indexedFilterError, type IndexedFilter } from "@/lib/xian";
import { cn } from "@/lib/utils";

interface TaskDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  task?: AutonomousTask | null;
  onSave: (task: Partial<AutonomousTask>) => Promise<void>;
  // Pre-fill the target agent when creating a new task (e.g. from an agent page).
  defaultTargetAgentId?: string;
}

function buildFormData(
  task: AutonomousTask | null | undefined,
  defaultTargetAgentId: string | undefined,
): Partial<AutonomousTask> {
  if (task) {
    return {
      name: task.name || "",
      description: task.description || "",
      cron: task.cron || "",
      xian_event: task.xian_event,
      prompt: task.prompt || "",
      enabled: task.enabled,
      target_agent_id: task.target_agent_id || "",
    };
  }
  return {
    name: "",
    description: "",
    cron: "0 0 * * *",
    prompt: "",
    enabled: true,
    target_agent_id: defaultTargetAgentId || "",
  };
}

function IndexedFilters({ rows, onChange, error, readOnly }: {
  rows: IndexedFilter[];
  onChange: (rows: IndexedFilter[]) => void;
  error: string | null;
  readOnly: boolean;
}) {
  const update = (index: number, row: IndexedFilter) => {
    onChange(rows.map((current, i) => i === index ? row : current));
  };

  return (
    <div className="grid gap-2 sm:col-span-2">
      <div className="flex items-center justify-between gap-2">
        <span className="font-medium">Indexed filters</span>
        {!readOnly && rows.length < 3 && (
          <Button type="button" size="sm" variant="outline"
            onClick={() => onChange([...rows, ["", ""]])}>
            Add filter
          </Button>
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        All fields must match the same event. For incoming transfers, set
        <code> to </code>to the recipient address.
      </p>
      {rows.map(([name, value], index) => (
        <div key={index} className="flex gap-2">
          <Input aria-label={`Field ${index + 1}`} placeholder="Field name" required
            className="w-1/3" value={name}
            onChange={(e) => update(index, [e.target.value, value])} />
          <Input aria-label={`Exact value ${index + 1}`} placeholder="Exact value"
            className="min-w-0 flex-1" value={value}
            onChange={(e) => update(index, [name, e.target.value])} />
          {!readOnly && (
            <Button type="button" size="sm" variant="ghost" aria-label={`Remove filter ${index + 1}`}
              onClick={() => onChange(rows.filter((_, i) => i !== index))}>
              Remove
            </Button>
          )}
        </div>
      ))}
      {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
    </div>
  );
}

export function TaskDialog({
  open,
  onOpenChange,
  task,
  onSave,
  defaultTargetAgentId,
}: TaskDialogProps) {
  const [filters, setFilters] = useState<IndexedFilter[]>(() =>
    Object.entries(task?.xian_event?.filters ?? {}),
  );
  const [loading, setLoading] = useState(false);
  const [formData, setFormData] = useState<Partial<AutonomousTask>>(() =>
    buildFormData(task, defaultTargetAgentId),
  );

  // Reset the form whenever the dialog (re)opens or its target task changes.
  // Tracking the inputs and syncing during render (instead of in an effect)
  // keeps the form in step without an extra commit + cascading render.
  const [synced, setSynced] = useState({ task, open, defaultTargetAgentId });
  if (
    synced.task !== task ||
    synced.open !== open ||
    synced.defaultTargetAgentId !== defaultTargetAgentId
  ) {
    setSynced({ task, open, defaultTargetAgentId });
    setFormData(buildFormData(task, defaultTargetAgentId));
    setFilters(Object.entries(task?.xian_event?.filters ?? {}));
  }

  const { networks, initialNetwork, unavailable } = useXianNetworks(open && !task);
  const trigger = formData.xian_event;
  const needsNetwork = trigger && !task && !networks.includes(trigger.network_id);
  const filterError = trigger && !task ? indexedFilterError(filters) : null;
  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (filterError || needsNetwork) return;
    setLoading(true);
    try {
      // Normalize an empty target agent to null (lead-orchestrated).
      const payload: Partial<AutonomousTask> = {
        ...formData,
        target_agent_id: formData.target_agent_id?.trim()
          ? formData.target_agent_id
          : null,
      };
      if (trigger && !task && filters.length) {
        payload.xian_event = { ...trigger, filters: Object.fromEntries(filters) };
      }
      await onSave(payload);
      onOpenChange(false);
    } catch (error) {
      console.error("Failed to save task:", error);
    } finally {
      setLoading(false);
    }
  };

  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent className="sm:max-w-[600px] max-h-[90vh] overflow-y-auto">
        <form onSubmit={handleSubmit}>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {task ? "Edit Autonomous Task" : "New Autonomous Task"}
            </AlertDialogTitle>
            <AlertDialogDescription>
              Configure the schedule and prompt for this autonomous team task.
            </AlertDialogDescription>
          </AlertDialogHeader>

          <div className="grid gap-4 py-4">
            <div className="grid gap-2">
              <label htmlFor="name" className="text-sm font-medium leading-none peer-disabled:cursor-not-allowed peer-disabled:opacity-70">
                Name
              </label>
              <Input
                id="name"
                value={formData.name || ""}
                onChange={(e) =>
                  setFormData({ ...formData, name: e.target.value })
                }
                placeholder="e.g. Daily News Summary"
              />
            </div>

            <div className="grid gap-2">
              <label htmlFor="description" className="text-sm font-medium leading-none peer-disabled:cursor-not-allowed peer-disabled:opacity-70">
                Description
              </label>
              <Input
                id="description"
                value={formData.description || ""}
                onChange={(e) =>
                  setFormData({ ...formData, description: e.target.value })
                }
                placeholder="Brief description of what this task does"
              />
            </div>

            {!task && (
              <label className="grid gap-2 text-sm font-medium">
                Trigger
                <select
                  className="h-9 rounded-md border bg-background px-3"
                  value={trigger ? "event" : "schedule"}
                  onChange={(e) => setFormData(e.target.value === "event"
                    ? { ...formData, cron: "", xian_event: { network_id: initialNetwork, contract: "", event: "" } }
                    : { ...formData, cron: "0 0 * * *", xian_event: null })}
                >
                  <option value="schedule">Schedule</option>
                  <option value="event" disabled={!networks.length}>
                    {networks.length ? "Xian event" : unavailable}
                  </option>
                </select>
              </label>
            )}
            {trigger ? (
              <fieldset disabled={!!task} className="grid gap-3 text-sm sm:grid-cols-2">
                <label className="grid gap-1">
                  Xian network
                  <select
                    className="h-9 rounded-md border bg-background px-3"
                    value={needsNetwork ? "" : trigger.network_id}
                    onChange={(e) => setFormData({ ...formData, xian_event: { ...trigger, network_id: e.target.value } })}
                  >
                    {needsNetwork && <option value="" disabled>Choose a network</option>}
                    {(task ? [trigger.network_id] : networks).map((n) => <option key={n}>{n}</option>)}
                  </select>
                </label>
                <label className="grid gap-1">
                  Cooldown (seconds)
                  <Input type="number" min={0} max={86400} value={trigger.cooldown_seconds ?? 0}
                    onChange={(e) => setFormData({ ...formData, xian_event: { ...trigger, cooldown_seconds: Number(e.target.value) } })} />
                </label>
                {(["contract", "event"] as const).map((field) => (
                  <label key={field} className="grid gap-1">
                    {field === "event" ? "Event" : "Contract"}
                    <Input required maxLength={128} value={trigger[field]}
                      placeholder={field === "event" ? "Transfer" : "currency"}
                      onChange={(e) => setFormData({ ...formData, xian_event: { ...trigger, [field]: e.target.value } })} />
                  </label>
                ))}
                {(!task || filters.length > 0) && (
                  <IndexedFilters rows={filters} onChange={setFilters}
                    error={filterError} readOnly={!!task} />
                )}
              </fieldset>
            ) : (
            <div className="grid gap-2">
              <label htmlFor="cron" className="text-sm font-medium leading-none peer-disabled:cursor-not-allowed peer-disabled:opacity-70">
                Cron Schedule <span className="text-destructive">*</span>
              </label>
              <div className="flex gap-2">
                <Input
                  id="cron"
                  value={formData.cron || ""}
                  onChange={(e) =>
                    setFormData({ ...formData, cron: e.target.value })
                  }
                  required
                  placeholder="0 0 * * *"
                  className="font-mono"
                />
              </div>
              <p className="text-[0.8rem] text-muted-foreground">
                Format: Minute Hour Day Month DayOfWeek (e.g., &quot;0 0 * * *&quot; for daily at midnight)
              </p>
            </div>

            )}
            <div className="grid gap-2">
              <label htmlFor="target_agent_id" className="text-sm font-medium leading-none peer-disabled:cursor-not-allowed peer-disabled:opacity-70">
                Target Agent {trigger ? "(required)" : "(optional)"}
              </label>
              <Input
                id="target_agent_id"
                required={!!trigger}
                value={formData.target_agent_id || ""}
                onChange={(e) =>
                  setFormData({ ...formData, target_agent_id: e.target.value })
                }
                placeholder={trigger ? "Agent ID" : "Leave empty to let the team lead decide"}
                className="font-mono"
              />
              <p className="text-[0.8rem] text-muted-foreground">
                {trigger
                  ? "Xian events need an indexed node and a target agent. Create a new task to change the event source."
                  : "When set, the task runs directly on that agent. Otherwise the team lead reads the prompt and delegates."}
              </p>
            </div>

            <div className="grid gap-2">
              <label htmlFor="prompt" className="text-sm font-medium leading-none peer-disabled:cursor-not-allowed peer-disabled:opacity-70">
                Trigger Prompt <span className="text-destructive">*</span>
              </label>
              <textarea
                id="prompt"
                value={formData.prompt || ""}
                onChange={(e) =>
                  setFormData({ ...formData, prompt: e.target.value })
                }
                required
                className={cn(
                  "flex min-h-[120px] w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50",
                )}
                placeholder="Instructions for the agent to execute..."
              />
            </div>

            <div className="flex items-center space-x-2">
              <input
                type="checkbox"
                id="enabled"
                checked={formData.enabled}
                onChange={(e) =>
                  setFormData({ ...formData, enabled: e.target.checked })
                }
                className="h-4 w-4 rounded border-input text-primary focus:ring-primary"
              />
              <label
                htmlFor="enabled"
                className="text-sm font-medium leading-none peer-disabled:cursor-not-allowed peer-disabled:opacity-70"
              >
                Enabled
              </label>
            </div>
          </div>

          <AlertDialogFooter>
            <AlertDialogCancel type="button" disabled={loading}>Cancel</AlertDialogCancel>
            <Button type="submit" disabled={loading || !!filterError || !!needsNetwork}>
              {loading ? "Saving..." : "Save"}
            </Button>
          </AlertDialogFooter>
        </form>
      </AlertDialogContent>
    </AlertDialog>
  );
}
