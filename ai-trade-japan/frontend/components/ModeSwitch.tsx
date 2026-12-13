"use client";
import { useApp } from "./AppContext";

export function ModeSwitch() {
  const { mode, setMode } = useApp();
  return (
    <div role="radiogroup" aria-label="モード" data-testid="mode-switch" className="glass grid grid-cols-2 gap-1 rounded-[22px] p-1.5">
      {(["cautious", "aggressive"] as const).map((m) => (
        <button
          key={m}
          type="button"
          role="radio"
          aria-checked={mode === m}
          data-testid={`mode-${m}`}
          onClick={() => mode !== m && void setMode(m)}
          className={`min-h-[44px] rounded-2xl text-sm font-bold tracking-wide transition ${mode === m ? "btn-gold" : "text-ink-muted"}`}
        >
          {m === "cautious" ? "慎重モード" : "積極モード"}
        </button>
      ))}
    </div>
  );
}
