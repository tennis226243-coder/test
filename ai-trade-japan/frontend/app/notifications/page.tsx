"use client";
import Link from "next/link";
import { useApp } from "@/components/AppContext";
import { Button, Empty, ErrorBox, Loading } from "@/components/ui";
import { ApiError, post } from "@/lib/api";
import { dateTime } from "@/lib/format";
import type { Notice } from "@/lib/types";
import { useApi } from "@/lib/useApi";

export default function NotificationsPage() {
  const { toast, refreshStatus } = useApp();
  const { data, error, reload } = useApi<{ items: Notice[]; unread: number }>("/notifications?limit=100", 30000);

  async function readAll() {
    try {
      await post("/notifications/read", { all: true });
      await Promise.all([reload(), refreshStatus()]);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "更新できませんでした", "error");
    }
  }

  async function readOne(n: Notice) {
    if (n.read) return;
    try {
      await post("/notifications/read", { ids: [n.id] });
      void refreshStatus();
    } catch {
      // 既読にできなくても画面の移動は続ける
    }
  }

  return (
    <div data-testid="page-notifications">
      <div className="flex items-center justify-between">
        <h1 className="text-lg font-extrabold">通知</h1>
        <Button variant="ghost" onClick={readAll} disabled={!data?.unread} testId="read-all" className="min-h-[40px]">
          すべて既読
        </Button>
      </div>
      <div className="mt-3">
        {error && <ErrorBox message={error} onRetry={reload} />}
        {!data && !error && <Loading />}
        {data && data.items.length === 0 && <Empty>通知はまだありません。取引時間中に自動で走査し、条件に合うと通知します。</Empty>}
        <ul className="space-y-2">
          {data?.items.map((n) => (
            <li key={n.id} data-testid="notice">
              <Link
                href={n.code ? `/analysis/${n.code}` : "/"}
                onClick={() => void readOne(n)}
                className={`block rounded-2xl border p-3 ${n.read ? "border-white/[0.06] bg-black/25" : "border-gold/40 bg-white/[0.04]"}`}
              >
                <p className="flex justify-between gap-2 text-xs text-ink-muted">
                  <span>{n.type_name}</span>
                  <span>{dateTime(n.created_at)}</span>
                </p>
                <p className="mt-0.5 font-bold">{n.title}</p>
                <p className="text-xs text-ink-muted">{n.body}</p>
              </Link>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
