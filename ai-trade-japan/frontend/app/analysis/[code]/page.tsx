import { readFileSync } from "node:fs";
import path from "node:path";
import AnalysisClient from "./AnalysisClient";

/** 閲覧専用版（静的ファイル）では、分析結果を作った銘柄のページだけを事前に作る。通常版はリクエストごとに表示する。 */
export function generateStaticParams(): { code: string }[] {
  if (process.env.NEXT_PUBLIC_STATIC !== "1") return [];
  const file = path.join(process.cwd(), "public", "data", "codes.json");
  const codes = JSON.parse(readFileSync(file, "utf-8")) as string[];
  return codes.map((code) => ({ code }));
}

export default function Page() {
  return <AnalysisClient />;
}
