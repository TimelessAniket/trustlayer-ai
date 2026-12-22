import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { ApiError } from "../../services/api";
import { evaluationService } from "../../services/evaluationService";
import type {
  EvaluationDefinitionSummary,
  EvaluationRunDetail,
} from "../../types/evaluation";
import { Button } from "../ui/Button";
import { ErrorBanner } from "../ui/ErrorBanner";
import { Input } from "../ui/Input";
import { Modal } from "../ui/Modal";
import { Select } from "../ui/Select";

export interface RunEvaluationModalProps {
  open: boolean;
  projectId: string;
  defaultTraceId?: string;
  onClose: () => void;
  onCompleted: (run: EvaluationRunDetail) => void;
}

export function RunEvaluationModal({
  open,
  projectId,
  defaultTraceId = "",
  onClose,
  onCompleted,
}: RunEvaluationModalProps) {
  const [definitions, setDefinitions] = useState<EvaluationDefinitionSummary[]>([]);
  const [loadingDefs, setLoadingDefs] = useState(false);
  const [traceId, setTraceId] = useState(defaultTraceId);
  const [definitionId, setDefinitionId] = useState("");
  const [idempotencyKey, setIdempotencyKey] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setTraceId(defaultTraceId);
    setIdempotencyKey("");
    setError(null);
    let active = true;
    setLoadingDefs(true);
    void (async () => {
      try {
        const res = await evaluationService.listDefinitions(projectId, {
          is_active: true,
          limit: 100,
          offset: 0,
        });
        if (!active) return;
        setDefinitions(res.items);
        setDefinitionId(res.items[0]?.id ?? "");
      } catch (err) {
        if (active) {
          setError(err instanceof ApiError ? err.message : "Unable to load active definitions.");
        }
      } finally {
        if (active) setLoadingDefs(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [open, projectId, defaultTraceId]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;
    setError(null);

    const trimmedTrace = traceId.trim();
    if (!trimmedTrace) {
      setError("Trace ID is required.");
      return;
    }
    if (!definitionId) {
      setError("Select an active evaluation definition.");
      return;
    }

    setSubmitting(true);
    try {
      const detail = await evaluationService.runEvaluation({
        trace_id: trimmedTrace,
        definition_id: definitionId,
        idempotency_key: idempotencyKey.trim() || null,
      });
      onCompleted(detail);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to run evaluation.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!submitting) onClose();
      }}
      title="Run evaluation"
      description="Executes synchronously through POST /api/v1/evaluations using the selected active definition."
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {error && <ErrorBanner title="Evaluation failed" message={error} />}

        <Input
          id="run-eval-trace-id"
          label="Trace ID"
          type="text"
          required
          disabled={submitting || Boolean(defaultTraceId)}
          value={traceId}
          onChange={(e) => setTraceId(e.target.value)}
          placeholder="00000000-0000-0000-0000-000000000000"
        />

        <Select
          id="run-eval-definition"
          label="Active definition"
          disabled={loadingDefs || submitting || definitions.length === 0}
          value={definitionId}
          onChange={(e) => setDefinitionId(e.target.value)}
          options={
            definitions.length === 0
              ? [{ value: "", label: loadingDefs ? "Loading..." : "No active definitions" }]
              : definitions.map((d) => ({
                  value: d.id,
                  label: `${d.name} (${d.version})`,
                }))
          }
        />

        <Input
          id="run-eval-idempotency"
          label="Idempotency key (optional)"
          type="text"
          maxLength={255}
          disabled={submitting}
          value={idempotencyKey}
          onChange={(e) => setIdempotencyKey(e.target.value)}
          hint="Replays the persisted run if submitted again with the same trace and definition."
        />

        <div className="flex items-center justify-end gap-2 pt-2">
          <Button variant="secondary" size="sm" disabled={submitting} onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            variant="primary"
            size="sm"
            loading={submitting}
            disabled={loadingDefs || !definitionId}
          >
            {submitting ? "Evaluating..." : "Run evaluation"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
