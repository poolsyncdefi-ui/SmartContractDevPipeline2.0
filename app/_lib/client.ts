/**
 * Client API minimal du dashboard.
 *
 * Base URL : NEXT_PUBLIC_API_URL (http://localhost:8000 par defaut).
 * Le backend est FastAPI ; les endpoints utilises sont ceux ajoutes par
 * le pipeline (workflows, security, artifacts, diffs).
 */

import type {
  ArtifactSummary,
  DiffRow,
  SecurityAuditResponse,
  SideBySideDiff,
  TaskSummary,
  WorkflowStatus,
} from "./types";

const BASE_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`HTTP ${res.status}: ${text.slice(0, 200)}`);
  }
  return (await res.json()) as T;
}

export const api = {
  // --- Workflows ---
  listWorkflows: () =>
    request<{ items: WorkflowStatus[]; total: number }>("/api/workflows/"),

  getWorkflow: (workflowId: string) =>
    request<WorkflowStatus>(`/api/workflows/${workflowId}`),

  executeWorkflow: (projectId: string) =>
    request<WorkflowStatus>("/api/workflows/execute", {
      method: "POST",
      body: JSON.stringify({ project_id: projectId }),
    }),

  planProject: (projectId: string) =>
    request<{ success: boolean; message: string }>(
      `/api/workflows/plan?project_id=${encodeURIComponent(projectId)}`,
      { method: "POST" },
    ),

  // --- Securite ---
  runSecurityAudit: (body: {
    code: string;
    contract_name?: string;
    level?: string;
  }) =>
    request<SecurityAuditResponse>("/api/security/audit", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // --- Artefacts ---
  listArtifacts: () =>
    request<{ items: ArtifactSummary[]; total: number }>("/api/artifacts/"),

  // --- Diff (revue HITL) ---
  getTaskDiff: (taskId: string, reference?: string) => {
    const qs = reference ? `?reference=${encodeURIComponent(reference)}` : "";
    return request<SideBySideDiff>(`/api/diffs/${taskId}${qs}`);
  },

  // --- Taches ---
  listTasks: (projectId: string) =>
    request<{ items: TaskSummary[]; total: number }>(
      `/api/tasks/?project_id=${encodeURIComponent(projectId)}`,
    ),
};