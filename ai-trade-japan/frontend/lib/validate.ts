// AI の説明文は画面に出す前に形を確かめる（バックエンドでも数値の検証をしている）
import type { Explanation } from "./types";

const isStr = (x: unknown, max: number): x is string => typeof x === "string" && x.length > 0 && x.length <= max;

export function validExplanation(x: unknown): x is Explanation {
  if (!x || typeof x !== "object") return false;
  const e = x as Record<string, unknown>;
  if (e.source !== "llm" && e.source !== "template") return false;
  if (!isStr(e.summary, 400)) return false;
  if (!Array.isArray(e.points) || e.points.length === 0 || e.points.length > 5) return false;
  if (!e.points.every((p) => isStr(p, 200))) return false;
  if (!Array.isArray(e.risks) || e.risks.length > 4 || !e.risks.every((p) => isStr(p, 200))) return false;
  if (typeof e.note !== "string") return false;
  return true;
}

export function isStockCode(s: string): boolean {
  return /^[0-9][0-9A-Z]{3}$/.test(s);
}

export function parsePositive(s: string): number | null {
  const n = Number(s.replace(/,/g, ""));
  return Number.isFinite(n) && n > 0 ? n : null;
}
