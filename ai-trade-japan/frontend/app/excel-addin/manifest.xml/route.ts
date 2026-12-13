/**
 * Excel アドインのマニフェスト（Excel にアドインを登録するための XML）。
 * 開いているアプリの URL（https）をもとに作る。秘密情報は含まない。
 */
import { manifestXml, originOf } from "@/lib/excelManifest";

export function GET(req: Request) {
  return new Response(manifestXml(originOf(req)), {
    headers: {
      "Content-Type": "application/xml; charset=utf-8",
      "Content-Disposition": 'attachment; filename="ai-trade-japan-rss.xml"',
      "Cache-Control": "no-store",
    },
  });
}
