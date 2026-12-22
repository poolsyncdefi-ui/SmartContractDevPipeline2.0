"use client";

/**
 * Page de revue HITL d'une tache : diff side-by-side + decision.
 * Appelle /api/diffs/{taskId} puis /api/tasks/{taskId}/human-validate.
 */

import React, { useCallback, useEffect, useState } from "react";
import { api } from "@/app/_lib/client";
import type { SideBySideDiff } from "@/app/_lib/types";
import DiffViewer from "@/components/DiffViewer";

const BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export default function TaskReviewPage({
  params,
}: {
  params: { taskId: string };
}) {
  const [diff, setDiff] = useState<SideBySideDiff | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setDiff(await api.getTaskDiff(params.taskId));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [params.taskId]);

  useEffect(() => {
    load();
  }, [load]);

  async function decide(approved: boolean) {
    try {
      const res = await fetch(`${BASE_URL}/api/tasks/${params.taskId}/human-validate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ approved, comments: approved ? "Approuve via dashboard" : "Rejete via dashboard" }),
      });
      setMessage(res.ok ? (approved ? "Tache approuvee." : "Tache rejetee.") : `Echec HTTP ${res.status}`);
      if (res.ok) await load();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <main className="p-6 max-w-6xl mx-auto">
      <h1 className="text-xl font-bold mb-2">Revue de la tache {params.taskId}</h1>
      <p className="text-sm text-gray-600 mb-4">
        Comparez le code genere au code de reference avant de valider.
      </p>

      {error && (
        <div className="mb-4 p-3 rounded bg-red-100 text-red-800 text-sm">{error}</div>
      )}
      {message && (
        <div className="mb-4 p-3 rounded bg-blue-100 text-blue-800 text-sm">{message}</div>
      )}

      {diff ? (
        <DiffViewer
          diff={diff}
          onApprove={() => decide(true)}
          onReject={() => decide(false)}
        />
      ) : (
        <p className="text-gray-500 text-sm">Chargement du diff...</p>
      )}
    </main>
  );
}