import Link from "next/link";

export default function NotFound() {
  return (
    <div className="py-16 text-center">
      <p className="text-lg font-bold">ページが見つかりません</p>
      <Link href="/" className="mt-4 inline-block rounded-xl bg-gold px-5 py-3 font-bold text-abyss">
        ホームへ戻る
      </Link>
    </div>
  );
}
