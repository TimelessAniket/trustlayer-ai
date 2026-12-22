import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { ApiError } from "../../services/api";
import { evaluationService } from "../../services/evaluationService";
import type { AgentSummary } from "../../types/agent";
import type {
  CriterionConfig,
  EvaluationCategory,
  EvaluatorCatalogItem,
} from "../../types/evaluation";
import { Badge } from "../ui/Badge";
import { Button } from "../ui/Button";
import { ErrorBanner } from "../ui/ErrorBanner";
import { Input } from "../ui/Input";
import { Modal } from "../ui/Modal";
import { Select } from "../ui/Select";

interface DraftCriterion {
  localId: string;
  type: string;
  metric_name: string;
  category: EvaluationCategory;
  weight: string;
  paramsText: string;
}

export interface DefinitionCreateModalProps {
  open: boolean;
  projectId: string;
  agents: AgentSummary[];
  catalog: EvaluatorCatalogItem[];
  onClose: () => void;
  onCreated: () => void;
}

function getRequiredParamKeys(item: EvaluatorCatalogItem | undefined): string[] {
  const required = item?.params_schema?.required;
  return Array.isArray(required) ? required.filter((k): k is string => typeof k === "string") : [];
}

function makeDraftCriterion(
  catalog: EvaluatorCatalogItem[],
  index: number,
): DraftCriterion {
  const first = catalog.find((c) => c.is_deterministic) ?? catalog[0];
  return {
    localId: `crit-${Date.now()}-${index}`,
    type: first?.evaluator_type ?? "",
    metric_name: first ? `${first.evaluator_type}_${index + 1}` : "",
    category: (first?.category as EvaluationCategory) ?? "task_completion",
    weight: "1",
    paramsText: "{}",
  };
}

export function DefinitionCreateModal({
  open,
  projectId,
  agents,
  catalog,
  onClose,
  onCreated,
}: DefinitionCreateModalProps) {
  const [name, setName] = useState("");
  const [version, setVersion] = useState("1.0.0");
  const [description, setDescription] = useState("");
  const [agentId, setAgentId] = useState("");
  const [isActive, setIsActive] = useState(true);
  const [criteria, setCriteria] = useState<DraftCriterion[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setName("");
    setVersion("1.0.0");
    setDescription("");
    setAgentId("");
    setIsActive(true);
    setError(null);
    setCriteria(catalog.length > 0 ? [makeDraftCriterion(catalog, 0)] : []);
  }, [open, catalog]);

  function updateCriterion(localId: string, patch: Partial<DraftCriterion>) {
    setCriteria((prev) => prev.map((c) => (c.localId === localId ? { ...c, ...patch } : c)));
  }

  function handleTypeChange(localId: string, nextType: string) {
    const info = catalog.find((item) => item.evaluator_type === nextType);
    updateCriterion(localId, {
      type: nextType,
      category: (info?.category as EvaluationCategory) ?? "task_completion",
    });
  }

  function addCriterion() {
    setCriteria((prev) => [...prev, makeDraftCriterion(catalog, prev.length)]);
  }

  function removeCriterion(localId: string) {
    setCriteria((prev) => prev.filter((c) => c.localId !== localId));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;
    setError(null);

    const trimmedName = name.trim();
    const trimmedVersion = version.trim();
    if (!trimmedName || !trimmedVersion) {
      setError("Name and version are required.");
      return;
    }
    if (criteria.length === 0) {
      setError("Add at least one evaluation criterion.");
      return;
    }

    const parsedCriteria: CriterionConfig[] = [];
    const seenMetrics = new Set<string>();

    for (const draft of criteria) {
      const metric = draft.metric_name.trim();
      if (!metric) {
        setError("Every criterion must have a metric name.");
        return;
      }
      if (seenMetrics.has(metric)) {
        setError(`Duplicate metric name '${metric}'.`);
        return;
      }
      seenMetrics.add(metric);

      const numericWeight = Number(draft.weight);
      if (!Number.isFinite(numericWeight) || numericWeight < 0) {
        setError(`Weight for '${metric}' must be a non-negative number.`);
        return;
      }

      let params: Record<string, unknown>;
      try {
        const val: unknown = JSON.parse(draft.paramsText.trim() || "{}");
        if (!val || typeof val !== "object" || Array.isArray(val)) {
          setError(`Parameters for '${metric}' must be a JSON object.`);
          return;
        }
        params = val as Record<string, unknown>;
      } catch {
        setError(`Parameters for '${metric}' must be valid JSON.`);
        return;
      }

      const info = catalog.find((c) => c.evaluator_type === draft.type);
      const requiredKeys = getRequiredParamKeys(info);
      const missingKeys = requiredKeys.filter((key) => !(key in params));
      if (missingKeys.length > 0) {
        setError(
          `Criterion '${metric}' (${draft.type}) is missing required parameter(s): ${missingKeys.join(", ")}.`,
        );
        return;
      }

      parsedCriteria.push({
        type: draft.type,
        metric_name: metric,
        category: draft.category,
        params,
        weight: numericWeight,
      });
    }

    setSubmitting(true);
    try {
      await evaluationService.createDefinition(projectId, {
        name: trimmedName,
        version: trimmedVersion,
        description: description.trim() || null,
        agent_id: agentId || null,
        criteria: parsedCriteria,
        is_active: isActive,
      });
      onCreated();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to create evaluation definition.");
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
      title="Create evaluation definition"
      description="Definitions are immutable after creation. To change criteria, create a new version."
      maxWidthClass="max-w-5xl"
    >
      <form onSubmit={handleSubmit} className="max-h-[75vh] space-y-4 overflow-y-auto pr-1">
        {error && <ErrorBanner title="Validation or request error" message={error} />}

        <div className="grid gap-3 sm:grid-cols-2">
          <Input
            id="def-name"
            label="Definition name"
            required
            maxLength={255}
            disabled={submitting}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="production-safety-suite"
          />
          <Input
            id="def-version"
            label="Version"
            required
            maxLength={32}
            disabled={submitting}
            value={version}
            onChange={(e) => setVersion(e.target.value)}
            placeholder="1.0.0"
          />
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <Input
            id="def-description"
            label="Description (optional)"
            disabled={submitting}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Checks completion and basic safety"
          />
          <Select
            id="def-agent"
            label="Agent scope (optional)"
            disabled={submitting}
            value={agentId}
            onChange={(e) => setAgentId(e.target.value)}
            options={[
              { value: "", label: "All agents in project" },
              ...agents.map((a) => ({ value: a.id, label: a.name })),
            ]}
          />
        </div>

        <div className="space-y-3 border-t border-slate-800 pt-4">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold tracking-wider text-slate-300 uppercase">
              Criteria ({criteria.length})
            </h3>
            <Button
              variant="secondary"
              size="sm"
              disabled={submitting || catalog.length === 0}
              onClick={addCriterion}
            >
              Add criterion
            </Button>
          </div>

          {criteria.map((crit, idx) => {
            const info = catalog.find((item) => item.evaluator_type === crit.type);
            const requiredKeys = getRequiredParamKeys(info);
            return (
              <div
                key={crit.localId}
                className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold text-white">Criterion {idx + 1}</span>
                    {info && (
                      <Badge variant={info.is_deterministic ? "info" : "warning"}>
                        {info.is_deterministic ? "deterministic" : "optional LLM"}
                      </Badge>
                    )}
                    {info && !info.available && (
                      <Badge variant="danger">server disabled</Badge>
                    )}
                  </div>
                  {criteria.length > 1 && (
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={submitting}
                      onClick={() => removeCriterion(crit.localId)}
                    >
                      Remove
                    </Button>
                  )}
                </div>

                {info?.description && (
                  <p className="text-xs text-slate-400">{info.description}</p>
                )}

                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1.3fr)_minmax(0,1.1fr)_minmax(0,0.55fr)]">
                  <Select
                    label="Evaluator"
                    title={crit.type}
                    disabled={submitting}
                    value={crit.type}
                    onChange={(e) => handleTypeChange(crit.localId, e.target.value)}
                    options={catalog.map((item) => ({
                      value: item.evaluator_type,
                      label: item.evaluator_type,
                    }))}
                  />
                  <Input
                    label="Metric name"
                    required
                    disabled={submitting}
                    value={crit.metric_name}
                    onChange={(e) =>
                      updateCriterion(crit.localId, { metric_name: e.target.value })
                    }
                  />
                  <Select
                    label="Category"
                    disabled={submitting || !info?.allows_any_category}
                    value={crit.category}
                    onChange={(e) =>
                      updateCriterion(crit.localId, {
                        category: e.target.value as EvaluationCategory,
                      })
                    }
                    options={(info?.supported_categories ?? [crit.category]).map((cat) => ({
                      value: cat,
                      label: cat,
                    }))}
                  />
                  <Input
                    label="Weight"
                    type="number"
                    min="0"
                    step="any"
                    required
                    disabled={submitting}
                    value={crit.weight}
                    onChange={(e) => updateCriterion(crit.localId, { weight: e.target.value })}
                  />
                </div>

                <div>
                  <label
                    htmlFor={`crit-params-${crit.localId}`}
                    className="mb-1 block text-xs font-medium text-slate-300"
                  >
                    Parameters (JSON object)
                    {requiredKeys.length > 0 && (
                      <span className="ml-2 font-normal text-amber-300">
                        Required: {requiredKeys.join(", ")}
                      </span>
                    )}
                  </label>
                  <textarea
                    id={`crit-params-${crit.localId}`}
                    rows={3}
                    disabled={submitting}
                    value={crit.paramsText}
                    onChange={(e) =>
                      updateCriterion(crit.localId, { paramsText: e.target.value })
                    }
                    className="block w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-slate-200 focus:border-sky-400 focus:outline-none disabled:opacity-60"
                  />
                </div>
              </div>
            );
          })}
        </div>

        <label className="flex items-center gap-2 text-xs text-slate-300">
          <input
            type="checkbox"
            disabled={submitting}
            checked={isActive}
            onChange={(e) => setIsActive(e.target.checked)}
            className="h-4 w-4 rounded border-slate-600 bg-slate-950 text-sky-500"
          />
          Active immediately
        </label>

        <div className="flex items-center justify-end gap-2 border-t border-slate-800 pt-4">
          <Button variant="secondary" size="sm" disabled={submitting} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" size="sm" loading={submitting}>
            {submitting ? "Creating..." : "Create definition"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
