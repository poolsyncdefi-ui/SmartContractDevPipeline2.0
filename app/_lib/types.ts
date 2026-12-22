/**
 * Types partages du dashboard (miroir des schemas FastAPI).
 */

export interface WorkflowStatus {
  workflow_id: string;
  status: string;
  running: boolean;
  completed_tasks: number;
  total_tasks: number;
  progress: number;
  current_task?: string | null;
  current_task_name?: string | null;
  error?: string | null;
  started_at?: string | null;
  duration?: number | null;
}

export interface DiffRow {
  left: string | null;
  right: string | null;
  left_number: number | null;
  right_number: number | null;
  type: "equal" | "added" | "removed" | "changed";
}

export interface SideBySideDiff {
  rows: DiffRow[];
  stats: { added: number; removed: number; unchanged: number };
  has_changes: boolean;
  left_name: string;
  right_name: string;
}

export interface Vulnerability {
  id: string;
  type: string;
  severity: string;
  title: string;
  description: string;
  location: string;
  line_start?: number | null;
  line_end?: number | null;
  impact: string;
  remediation: string;
}

export interface SecurityAuditResponse {
  report: Record<string, unknown>;
  vulnerabilities: Vulnerability[];
  secure: boolean;
  score: number;
  level: string;
  passed: boolean;
  total_vulnerabilities: number;
  critical_count: number;
  high_count: number;
  medium_count: number;
  low_count: number;
}

export interface TaskSummary {
  id: string;
  name: string;
  state: string;
  task_type?: string;
  project_id?: string;
}

export interface ArtifactSummary {
  id: string;
  type: string;
  name: string;
  version: string;
  created_at: string;
  task_id?: string | null;
  tags: string[];
}