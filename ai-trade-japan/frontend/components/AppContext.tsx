"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiError, getToken, put, STATIC_MODE } from "@/lib/api";
import type { DataStatus, Mode, Notice, Settings } from "@/lib/types";

interface StatusResponse extends DataStatus {
  unread: number;
  mode: Mode;
  last_scan: string | null;
  last_scan_error: string | null;
  refreshing: boolean;
  last_refresh: { id: number; status: string; message: string; finished_at: string | null } | null;
}

interface Ctx {
  status: StatusResponse | null;
  mode: Mode | null;
  setMode: (m: Mode) => Promise<void>;
  refreshStatus: () => Promise<void>;
  toast: (text: string, kind?: "info" | "error") => void;
  version: number; // モード変更・株価データ更新の後に各画面を再読み込みさせるための番号
  bump: () => void;
}

const AppCtx = createContext<Ctx | null>(null);

export function useApp(): Ctx {
  const c = useContext(AppCtx);
  if (!c) throw new Error("AppProvider の外で使われています");
  return c;
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<StatusResponse | null>(null);
  const [toasts, setToasts] = useState<{ id: number; text: string; kind: "info" | "error" }[]>([]);
  const [version, setVersion] = useState(0);
  const nextId = useRef(1);
  const bump = useCallback(() => setVersion((v) => v + 1), []);

  const toast = useCallback((text: string, kind: "info" | "error" = "info") => {
    const id = nextId.current++;
    setToasts((t) => [...t.slice(-2), { id, text, kind }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4500);
  }, []);

  const refreshStatus = useCallback(async () => {
    try {
      setStatus(await api<StatusResponse>("/status"));
    } catch {
      setStatus((s) => (s ? { ...s, state: "error", message: "サーバーに接続できません" } : s));
    }
  }, []);

  const setMode = useCallback(
    async (m: Mode) => {
      try {
        await put<Settings>("/settings", { mode: m });
        setStatus((s) => (s ? { ...s, mode: m } : s));
        setVersion((v) => v + 1);
        toast(m === "cautious" ? "慎重モードに切り替えました" : "積極モードに切り替えました");
      } catch (e) {
        toast(e instanceof ApiError ? e.message : "切り替えに失敗しました", "error");
      }
    },
    [toast],
  );

  useEffect(() => {
    void refreshStatus();
    const id = setInterval(() => document.visibilityState === "visible" && void refreshStatus(), 20000);
    return () => clearInterval(id);
  }, [refreshStatus]);

  // WebSocket：新しい通知をすぐ表示する（つながらない場合は上の定期取得で補う）
  useEffect(() => {
    if (STATIC_MODE) return; // 閲覧専用版にはサーバーがない
    let ws: WebSocket | null = null;
    let closed = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    const connect = () => {
      const url =
        process.env.NEXT_PUBLIC_WS_URL ||
        `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/stream`;
      try {
        ws = new WebSocket(url);
      } catch {
        return;
      }
      ws.onopen = () => {
        const token = getToken();
        if (token) ws?.send(JSON.stringify({ token }));
      };
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(String(ev.data)) as { type: string; data?: unknown };
          if (msg.type === "notification" && msg.data) {
            toast((msg.data as Notice).title);
            void refreshStatus();
          } else if (msg.type === "refresh") {
            // 自動更新（または別の画面での更新）が終わった：各画面を新しいデータで読み直す
            void refreshStatus();
            setVersion((v) => v + 1);
          }
        } catch {
          // 形式の違うメッセージは無視
        }
      };
      ws.onclose = () => {
        if (!closed) retry = setTimeout(connect, 15000);
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(retry);
      ws?.close();
    };
  }, [toast, refreshStatus]);

  useEffect(() => {
    // 閲覧専用版ではサービスワーカーを使わない（公開先のパスが違い、殻のキャッシュが合わないため）
    if (!STATIC_MODE && "serviceWorker" in navigator && process.env.NODE_ENV === "production") {
      navigator.serviceWorker.register("/sw.js").catch(() => undefined);
    }
  }, []);

  const value = useMemo(
    () => ({ status, mode: status?.mode ?? null, setMode, refreshStatus, toast, version, bump }),
    [status, setMode, refreshStatus, toast, version, bump],
  );

  return (
    <AppCtx.Provider value={value}>
      {children}
      <div className="pointer-events-none fixed inset-x-0 top-16 z-50 flex flex-col items-center gap-2 px-4">
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            data-testid="toast"
            className={`pointer-events-auto max-w-md rounded-xl border px-4 py-2 text-sm shadow-xl ${
              t.kind === "error" ? "border-up/50 bg-[#2a0f14] text-up" : "border-gold/40 bg-white/[0.06] text-ink"
            }`}
          >
            {t.text}
          </div>
        ))}
      </div>
    </AppCtx.Provider>
  );
}
