"use client";

import { Delete } from "lucide-react";

import { Button } from "@/components/ui/button";

export type NumpadTargetMode = "qty" | "discount";

const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", ".", "0", "00"];

export function NumpadPanel({
  mode,
  onModeChange,
  buffer,
  selectedLabel,
  onKeyPress,
  onBackspace,
  onClear,
  onApply,
}: {
  mode: NumpadTargetMode;
  onModeChange: (next: NumpadTargetMode) => void;
  buffer: string;
  selectedLabel: string | null;
  onKeyPress: (key: string) => void;
  onBackspace: () => void;
  onClear: () => void;
  onApply: () => void;
}) {
  return (
    <div className="rounded-lg border bg-card p-3 shadow-xs">
      <div className="mb-2 flex items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
            Touch Numpad
          </div>
          <div className="truncate text-xs font-medium">
            {selectedLabel ?? "Select a cart line"}
          </div>
        </div>
        <div className="flex rounded-md border p-0.5 text-xs">
          <button
            type="button"
            onClick={() => onModeChange("qty")}
            className={`rounded px-2 py-1 font-medium transition ${
              mode === "qty" ? "bg-primary text-primary-foreground" : "text-muted-foreground"
            }`}
          >
            Qty
          </button>
          <button
            type="button"
            onClick={() => onModeChange("discount")}
            className={`rounded px-2 py-1 font-medium transition ${
              mode === "discount" ? "bg-primary text-primary-foreground" : "text-muted-foreground"
            }`}
          >
            Disc ₹
          </button>
        </div>
      </div>

      <div className="mb-2 flex items-center justify-between rounded-md border bg-muted/40 px-3 py-1.5 font-mono text-base font-semibold tabular-nums">
        <span className="text-xs font-normal text-muted-foreground">
          {mode === "qty" ? "QTY" : "DISC ₹"}
        </span>
        <span>{buffer || "0"}</span>
      </div>

      <div className="grid grid-cols-3 gap-1.5">
        {KEYS.map((k) => (
          <Button
            key={k}
            type="button"
            variant="outline"
            size="sm"
            disabled={!selectedLabel}
            onClick={() => onKeyPress(k)}
            className="h-9 font-mono text-sm font-semibold"
          >
            {k}
          </Button>
        ))}
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={!selectedLabel}
          onClick={onBackspace}
          className="h-9"
          aria-label="Backspace"
        >
          <Delete className="h-4 w-4" />
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={!selectedLabel}
          onClick={onClear}
          className="h-9 text-xs"
        >
          Clear
        </Button>
        <Button
          type="button"
          size="sm"
          disabled={!selectedLabel || !buffer}
          onClick={onApply}
          className="h-9 font-semibold"
        >
          Apply
        </Button>
      </div>
    </div>
  );
}
