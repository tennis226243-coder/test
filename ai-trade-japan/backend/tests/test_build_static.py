"""閲覧専用版（GitHub Pages）のファイル名の規則（frontend/lib/api.ts の staticKey と同じ）。"""
from scripts.build_static import static_key


def test_static_key_matches_frontend():
    assert static_key("/status") == "status"
    assert static_key("/screening?v=3") == "screening"
    assert static_key("/stocks/7203/bars?tf=5m") == "stocks__7203__bars--tf-5m"
    assert static_key("/notifications?limit=100") == "notifications--limit-100"
    assert static_key("/stocks/7203/forecast?steps=6&v=2") == "stocks__7203__forecast--steps-6"
    assert static_key("/x?b=2&a=1") == "x--a-1_b-2"
    assert static_key("/a b") == "a~20b"
