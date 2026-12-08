"use client";
import { useApp } from "./AppContext";

export function ModeSwitch() {
  const { mode, setMode } = useApp();
  return (
    <div role="radiogroup" aria-label="モード" data-testid="mode-switch" className="grid grid-cols-2 gap-1 rounded-2xl border border-navy-600 bg-navy-900 p-1">
      {(["cautious", "aggressive"] as const).map((m) => (
        <button
          key={m}
          type="button"
          role="radio"
          aria-checked={mode === m}
          data-testid={`mode-${m}`}
          onClick={() => mode !== m && void setMode(m)}
          className={`min-h-[44px] rounded-xl text-sm font-bold transition ${mode === m ? "bg-gold text-abyss" : "text-ink-muted"}`}
        >
          {m === "cautious" ? "慎重モード" : "積極モード"}
        </button>
      ))}
    </div>
  );
}
