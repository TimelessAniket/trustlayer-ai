import { useEffect, useState } from "react";

import { PageHeader } from "../components/layout/PageHeader";
import { ApiKeysTab } from "../components/settings/ApiKeysTab";
import { GeneralSettingsTab } from "../components/settings/GeneralSettingsTab";
import { MembersTab } from "../components/settings/MembersTab";
import { StatusBadge } from "../components/ui/StatusBadge";
import { Tabs } from "../components/ui/Tabs";
import type { Project, ProjectRole } from "../types/project";

export type SettingsTabId = "general" | "members" | "api-keys";

export interface ProjectSettingsPageProps {
  project: Project;
  role: ProjectRole | null;
  initialTab?: SettingsTabId;
  initialAgentId?: string;
  onProjectUpdated: (updated: Project) => void;
  onProjectDeleted: (projectId: string) => void;
}

export function ProjectSettingsPage({
  project,
  role,
  initialTab = "general",
  initialAgentId,
  onProjectUpdated,
  onProjectDeleted,
}: ProjectSettingsPageProps) {
  const [activeTab, setActiveTab] = useState<SettingsTabId>(initialTab);

  useEffect(() => {
    setActiveTab(initialTab);
  }, [initialTab, project.id]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Project Settings"
        description={`Configuration, members, and API keys for ${project.name}.`}
        badge={role ? <StatusBadge status={role} /> : undefined}
      />

      <Tabs<SettingsTabId>
        ariaLabel="Project settings sections"
        activeId={activeTab}
        onChange={setActiveTab}
        items={[
          { id: "general", label: "General" },
          { id: "members", label: "Members" },
          { id: "api-keys", label: "API Keys" },
        ]}
      >
        {activeTab === "general" && (
          <GeneralSettingsTab
            project={project}
            role={role}
            onProjectUpdated={onProjectUpdated}
            onProjectDeleted={onProjectDeleted}
          />
        )}
        {activeTab === "members" && <MembersTab projectId={project.id} role={role} />}
        {activeTab === "api-keys" && (
          <ApiKeysTab
            projectId={project.id}
            role={role}
            initialAgentId={initialAgentId}
          />
        )}
      </Tabs>
    </div>
  );
}
