import type { AgentSummary } from "../../types/agent";
import { Button } from "../ui/Button";
import { ErrorBanner } from "../ui/ErrorBanner";
import { Modal } from "../ui/Modal";

export interface DeleteAgentModalProps {
  open: boolean;
  agent: AgentSummary | null;
  deleting: boolean;
  error: string | null;
  onClose: () => void;
  onConfirm: () => void;
}

export function DeleteAgentModal({
  open,
  agent,
  deleting,
  error,
  onClose,
  onConfirm,
}: DeleteAgentModalProps) {
  return (
    <Modal
      open={open}
      onClose={() => {
        if (!deleting) onClose();
      }}
      title="Delete agent"
      description="This action permanently deletes the agent and its associated traces, spans, evaluations, and API keys."
    >
      <div className="space-y-4">
        {error && <ErrorBanner title="Deletion failed" message={error} />}
        <p className="text-sm text-slate-300">
          Are you sure you want to delete{" "}
          <span className="font-semibold text-white">{agent?.name}</span>?
        </p>
        <div className="flex items-center justify-end gap-2 pt-2">
          <Button variant="secondary" size="sm" disabled={deleting} onClick={onClose}>
            Cancel
          </Button>
          <Button variant="danger" size="sm" loading={deleting} onClick={onConfirm}>
            {deleting ? "Deleting..." : "Delete agent"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
