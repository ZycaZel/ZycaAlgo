import json

from amber import zyca


def test_reads_local_zycaalgo_data(tmp_path, monkeypatch):
    (tmp_path / "latest.json").write_text(json.dumps({
        "date": "2026-12-04", "cluster_tickers": {"BBB": 2},
        "qualifying_buys": [{"ticker": "AAA", "total": 100_000}, {"ticker": "BBB", "total": 900_000}]}))
    (tmp_path / "positions_state.json").write_text(json.dumps({
        "OLD": {"entry_date": "2026-08-05", "entry_price": 10, "qty": 5},
        "NEW": {"entry_date": "2026-10-01", "entry_price": 20, "qty": 3}}))
    monkeypatch.setenv("ZYCAALGO_DATA", str(tmp_path))
    date, buys, clusters, src = zyca.insider_buys(remote=False)
    assert date == "2026-12-04" and list(buys["ticker"]) == ["BBB", "AAA"] and "BBB" in clusters
    assert src == "local data/"
    pos, _ = zyca.positions(remote=False)
    assert list(pos["ticker"]) == ["NEW", "OLD"]


def test_default_data_dir_is_the_repo_data_folder(monkeypatch):
    monkeypatch.delenv("ZYCAALGO_DATA", raising=False)
    assert (zyca.local_dir() / "latest.json").exists()   # terminal/../data in the ZycaAlgo repo
