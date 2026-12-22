"use client";

/**
 * Visualiseur de diff side-by-side (revue HITL).
 *
 * Affiche le code de reference (master) a gauche et le code genere a droite,
 * avec mise en evidence des ajouts (vert), suppressions (rouge) et
 * modifications (orange). Alimente l'UI decrite par la spec V6 §7.
 */

import React from "react";
import type { SideBySideDiff } from "@/app/_lib/types";

export interface DiffViewerProps {
  diff: SideBySideDiff;
  onApprove?: () => void;
  onReject?: () => void;
}

const ROW_STYLES: Record<string, string> = {
  equal: "bg-transparent",
  added: "bg-green-50 border-l-2 border-green-500",
  removed: "bg-red-50 border-l-2 border-red-500",
  changed: "bg-amber-50 border-l-2 border-amber-500",
};

export default function DiffViewer({ diff, onApprove, onReject }: DiffViewerProps) {
  return (
    <div className="border rounded-lg overflow-hidden">
      {/* En-tete : statistiques */}
      <div className="flex items-center justify-between px-4 py-2 bg-gray-50 border-b text-sm">
        <div className="font-mono">
          <span className="text-green-700">+{diff.stats.added}</span>{" "}
          <span className="text-red-700">-{diff.stats.removed}</span>{" "}
          <span className="text-gray-500">{diff.stats.unchanged} inchanges</span>
        </div>
        <div className="flex gap-2">
          {onApprove && (
            <button
              className="px-3 py-1 rounded bg-green-600 text-white hover:bg-green-700"
              onClick={onApprove}
            >
              Approuver
            </button>
          )}
          {onReject && (
            <button
              className="px-3 py-1 rounded bg-red-600 text-white hover:bg-red-700"
              onClick={onReject}
            >
              Rejeter
            </button>
          )}
        </div>
      </div>

      {/* Colonnes */}
      <div className="grid grid-cols-2 font-mono text-sm">
        <div className="px-3 py-1 bg-gray-100 border-b border-r font-semibold">
          {diff.left_name}
        </div>
        <div className="px-3 py-1 bg-gray-100 border-b font-semibold">
          {diff.right_name}
        </div>
      </div>

      {/* Lignes */}
      <div className="font-mono text-xs">
        {diff.rows.map((row, i) => (
          <div key={i} className={`grid grid-cols-2 ${ROW_STYLES[row.type]}`}>
            <div className="flex border-r border-gray-200">
              <span className="w-10 shrink-0 text-right pr-2 text-gray-400 select-none">
                {row.left_number ?? ""}
              </span>
              <pre className="whitespace-pre-wrap break-words flex-1">
                {row.left ?? ""}
              </pre>
            </div>
            <div className="flex">
              <span className="w-10 shrink-0 text-right pr-2 text-gray-400 select-none">
                {row.right_number ?? ""}
              </span>
              <pre className="whitespace-pre-wrap break-words flex-1">
                {row.right ?? ""}
              </pre>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}