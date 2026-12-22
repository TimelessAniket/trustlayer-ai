import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import type { Agent, AgentCreatePayload, AgentUpdatePayload } from "../../types/agent";
import { ApiError } from "../../services/api";
import { agentService } from "../../services/agentService";
import { Button } from "../ui/Button";
import { ErrorBanner } from "../ui/ErrorBanner";
import { Input } from "../ui/Input";
import { Modal } from "../ui/Modal";
import { Select } from "../ui/Select";

const FRAMEWORK_REGEX = /^[a-z][a-z0-9_-]{0,63}$/;
const KNOWN_FRAMEWORKS = ["custom", "langgraph", "other"];

export interface AgentFormModalProps {
  open: boolean;
  onClose: () => void;
  projectId: string;
  agent?: Agent | null;
  onSaved: (agent: Agent) => void;
}

export function AgentFormModal({
  open,
  onClose,
  projectId,
  agent = null,
  onSaved,
}: AgentFormModalProps) {
  const isEditing = agent !== null;
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [frameworkPreset, setFrameworkPreset] = useState("custom");
  const [customFramework, setCustomFramework] = useState("");
  const [configText, setConfigText] = useState("{}");
  const [isActive, setIsActive] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setError(null);
    if (agent) {
      setName(agent.name);
      setDescription(agent.description ?? "");
      if (KNOWN_FRAMEWORKS.includes(agent.framework)) {
        setFrameworkPreset(agent.framework);
        setCustomFramework("");
      } else {
        setFrameworkPreset("other");
        setCustomFramework(agent.framework);
      }
      setConfigText(JSON.stringify(agent.configuration ?? {}, null, 2));
      setIsActive(agent.is_active);
    } else {
      setName("");
      setDescription("");
      setFrameworkPreset("custom");
      setCustomFramework("");
      setConfigText("{}");
      setIsActive(true);
    }
  }, [open, agent]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;
    setError(null);

    const trimmedName = name.trim();
    if (!trimmedName) {
      setError("Agent name is required.");
      return;
    }

    const rawFramework =
      frameworkPreset === "other" && customFramework.trim()
        ? customFramework.trim().toLowerCase()
        : frameworkPreset;

    if (!FRAMEWORK_REGEX.test(rawFramework)) {
      setError(
        "Framework must start with a lowercase letter and contain only lowercase letters, digits, hyphens, or underscores (max 64 chars).",
      );
      return;
    }

    let parsedConfig: Record<string, unknown>;
    try {
      const value: unknown = JSON.parse(configText.trim() || "{}");
      if (!value || typeof value !== "object" || Array.isArray(value)) {
        setError("Configuration must be a valid JSON object.");
        return;
      }
      parsedConfig = value as Record<string, unknown>;
    } catch {
      setError("Configuration must be valid JSON.");
      return;
    }

    setSubmitting(true);
    try {
      if (isEditing && agent) {
        const payload: AgentUpdatePayload = {
          name: trimmedName,
          description: description.trim() || null,
          framework: rawFramework,
          configuration: parsedConfig,
        };
        const updated = await agentService.updateAgent(agent.id, payload);
        onSaved(updated);
      } else {
        const payload: AgentCreatePayload = {
          name: trimmedName,
          description: description.trim() || null,
          framework: rawFramework,
          configuration: parsedConfig,
          is_active: isActive,
        };
        const created = await agentService.createAgent(projectId, payload);
        onSaved(created);
      }
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to save agent.");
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
      title={isEditing ? "Edit agent" : "Register agent"}
      description={
        isEditing
          ? "Update agent metadata and configuration. Status is controlled separately."
          : "Register a new AI agent under this project. Do not place API keys or secrets in configuration."
      }
      maxWidthClass="max-w-xl"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {error && <ErrorBanner title="Validation or request error" message={error} />}

        <Input
          id="agent-name"
          label="Agent name"
          type="text"
          required
          maxLength={255}
          disabled={submitting}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Customer Support Assistant"
        />

        <Input
          id="agent-description"
          label="Description (optional)"
          type="text"
          disabled={submitting}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="Handles tier-1 customer questions"
        />

        <Select
          id="agent-framework"
          label="Framework"
          disabled={submitting}
          value={frameworkPreset}
          onChange={(e) => setFrameworkPreset(e.target.value)}
          options={[
            { value: "custom", label: "Custom" },
            { value: "langgraph", label: "LangGraph" },
            { value: "other", label: "Other" },
          ]}
        />

        {frameworkPreset === "other" && (
          <Input
            id="agent-custom-framework"
            label="Custom framework identifier (optional)"
            type="text"
            maxLength={64}
            disabled={submitting}
            value={customFramework}
            onChange={(e) => setCustomFramework(e.target.value)}
            placeholder="autogen"
            hint="Lowercase letters, digits, hyphens, or underscores."
          />
        )}

        <div>
          <label
            htmlFor="agent-configuration"
            className="mb-1 block text-xs font-medium text-slate-300"
          >
            Configuration (JSON object)
          </label>
          <textarea
            id="agent-configuration"
            rows={5}
            disabled={submitting}
            value={configText}
            onChange={(e) => setConfigText(e.target.value)}
            className="block w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-slate-200 transition-colors focus:border-sky-400 focus:outline-none disabled:opacity-60"
            placeholder="{}"
          />
          <p className="mt-1 text-xs text-slate-500">
            Never store API keys or credentials inside agent configuration.
          </p>
        </div>

        {!isEditing && (
          <label className="flex items-center gap-2 text-xs text-slate-300">
            <input
              type="checkbox"
              disabled={submitting}
              checked={isActive}
              onChange={(e) => setIsActive(e.target.checked)}
              className="h-4 w-4 rounded border-slate-600 bg-slate-950 text-sky-500 focus:ring-sky-400"
            />
            Active immediately (allows trace ingestion with scoped API keys)
          </label>
        )}

        <div className="flex items-center justify-end gap-2 pt-2">
          <Button variant="secondary" size="sm" disabled={submitting} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" size="sm" loading={submitting}>
            {submitting
              ? isEditing
                ? "Saving..."
                : "Registering..."
              : isEditing
                ? "Save changes"
                : "Register agent"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
