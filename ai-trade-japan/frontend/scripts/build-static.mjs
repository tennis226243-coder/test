// 閲覧専用版（GitHub Pages）を書き出す：node scripts/build-static.mjs /test/ai-trade
// 事前に backend/scripts/build_static.py で public/data を作っておく。
// サーバーでしか作れないルート（Excel アドインのマニフェスト）は書き出しの間だけ外し、終わったら必ず戻す。
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const basePath = (process.argv[2] ?? "").replace(/\/+$/, "");
if (basePath && !basePath.startsWith("/")) throw new Error("公開先のパスは / で始めてください（例 /test/ai-trade）");
if (!existsSync(path.join(root, "public", "data", "codes.json"))) {
  throw new Error("public/data がありません。先に backend/scripts/build_static.py を実行してください");
}

const SERVER_ONLY = ["app/excel-addin/manifest.xml"];
const stash = path.join(root, ".static-stash");
rmSync(stash, { recursive: true, force: true });
mkdirSync(stash, { recursive: true });
const moved = [];
try {
  for (const rel of SERVER_ONLY) {
    const from = path.join(root, rel);
    if (existsSync(from)) {
      const to = path.join(stash, rel.replace(/\//g, "__"));
      renameSync(from, to);
      moved.push([from, to]);
    }
  }
  execFileSync("npx", ["next", "build"], {
    cwd: root,
    stdio: "inherit",
    env: { ...process.env, NEXT_PUBLIC_STATIC: "1", NEXT_PUBLIC_BASE_PATH: basePath },
  });
} finally {
  for (const [from, to] of moved) renameSync(to, from);
  rmSync(stash, { recursive: true, force: true });
}

// ホーム画面に追加したときの起動先・アイコンを公開先のパスに合わせる
const manifestPath = path.join(root, "out", "manifest.webmanifest");
const m = JSON.parse(readFileSync(manifestPath, "utf-8"));
m.start_url = `${basePath}/`;
m.scope = `${basePath}/`;
m.name = `${m.name}（閲覧専用）`;
m.icons = m.icons.map((i) => ({ ...i, src: `${basePath}${i.src}` }));
writeFileSync(manifestPath, JSON.stringify(m, null, 2));
// 通常版のサービスワーカーは公開先のパスに合わないため置かない
rmSync(path.join(root, "out", "sw.js"), { force: true });
console.log(`書き出しました：out/（公開先のパス ${basePath || "/"}）`);
