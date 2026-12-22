"use client";

/**
 * Dashboard principal : vue d'ensemble du pipeline.
 *
 * - Liste les workflows recents (etat, progression).
 * - Permet de lancer l'execution d'un projet.
 * - Affiche les derniers audits de securite.
 */

import React, { useCallback, useEffect, useState } from "react";
import { api } from "@/app/_lib/client";
import type { SecurityAuditResponse, WorkflowStatus } from "@/app/_lib/types";

export default function HomePage() {
  const [workflows, setWorkflows] = useState<WorkflowStatus[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [projectId, setProjectId] = useState("");
  const [busy, setBusy] = useState(false);
  const [audit, setAudit] = useState<SecurityAuditResponse | null>(null);

  const refresh = useCallback(async () => {
    try {
      const res = await api.listWorkflows();
      setWorkflows(res.items || []);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function runPipeline() {
    if (!projectId.trim()) return;
    setBusy(true);
    try {
      await api.executeWorkflow(projectId.trim());
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function runAudit() {
    setBusy(true);
    try {
      const result = await api.runSecurityAudit({
        code: "// SPDX-License-Identifier: MIT\npragma solidity ^0.8.24;\ncontract Demo {}\n",
        contract_name: "Demo",
        level: "level_1",
      });
      setAudit(result);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="p-6 max-w-5xl mx-auto">
      <h1 className="text-2xl font-bold mb-6">
        Smart Contract Dev Pipeline 2.0
      </h1>

      {error && (
        <div className="mb-4 p-3 rounded bg-red-100 text-red-800 text-sm">
          {error}
        </div>
      )}

      {/* Actions */}
      <section className="mb-8 p-4 border rounded bg-white">
        <h2 className="font-semibold mb-3">Lancer le pipeline</h2>
        <div className="flex gap-2">
          <input
            className="border rounded px-3 py-2 flex-1"
            placeholder="ID du projet (ex: proj_123)"
            value={projectId}
            onChange={(e) => setProjectId(e.target.value)}
          />
          <button
            className="px-4 py-2 rounded bg-blue-600 text-white disabled:opacity-50"
            disabled={busy || !projectId.trim()}
            onClick={runPipeline}
          >
            Executer
          </button>
          <button
            className="px-4 py-2 rounded border disabled:opacity-50"
            disabled={busy}
            onClick={runAudit}
          >
            Audit demo
          </button>
        </div>
      </section>

      {/* Workflows */}
      <section className="mb-8">
        <h2 className="font-semibold mb-3">Workflows recents</h2>
        {workflows.length === 0 ? (
          <p className="text-gray-500 text-sm">Aucune execution pour l'instant.</p>
        ) : (
          <table className="w-full text-sm border rounded bg-white">
            <thead className="bg-gray-100">
              <tr>
                <th className="text-left px-3 py-2">ID</th>
                <th className="text-left px-3 py-2">Statut</th>
                <th className="text-left px-3 py-2">Progression</th>
                <th className="text-left px-3 py-2">Duree</th>
              </tr>
            </thead>
            <tbody>
              {workflows.map((w) => (
                <tr key={w.workflow_id} className="border-t">
                  <td className="px-3 py-2 font-mono text-xs">{w.workflow_id}</td>
                  <td className="px-3 py-2">{w.status}</td>
                  <td className="px-3 py-2">
                    {w.completed_tasks}/{w.total_tasks} ({w.progress.toFixed(0)}%)
                  </td>
                  <td className="px-3 py-2">
                    {w.duration != null ? `${w.duration.toFixed(2)}s` : "-"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {/* Audit */}
      {audit && (
        <section className="p-4 border rounded bg-white">
          <h2 className="font-semibold mb-2">
            Audit securite — score {audit.score.toFixed(0)}/100
          </h2>
          <p className="text-sm text-gray-600 mb-2">
            {audit.secure ? "Aucune vulnerabilite bloquante." : "Vulnerabilites detectees."}
          </p>
          <ul className="list-disc pl-5 text-sm">
            {audit.vulnerabilities.map((v) => (
              <li key={v.id}>
                <span className="font-semibold uppercase">{v.severity}</span>{" "}
                {v.title} — {v.location}
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}