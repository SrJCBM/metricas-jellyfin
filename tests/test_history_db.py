import pytest

from monitor import history_db as db


@pytest.mark.parametrize("count", [0, 1, 3, 4, 11, 1001])
def test_bucket_equivalence(tmp_path, monkeypatch, count):
    monkeypatch.setattr(db, "DB_FILE", tmp_path / "history.db")
    monkeypatch.setattr(db.time, "time", lambda: 10000)
    db.init()
    with db._connect() as conn:
        conn.executemany(
            "INSERT INTO metrics (ts, hora, cpu_pct, sesiones, transcoding) VALUES (?, ?, ?, ?, ?)",
            [(9000 + i, str(i), None if i % 3 else i / 7, i % 4, i % 2)
             for i in range(-1, count)],
        )
    raw = db.query_raw(1_000 / 60)
    assert len(raw) == count
    assert all(row["gpu_pct"] == "" for row in raw)
    expected = []
    width = count / 3
    for i in range(3 if count > 3 else 0):
        rows = raw[int(i * width):int((i + 1) * width)]
        row = rows[0].copy()
        values = [r["cpu_pct"] for r in rows if r["cpu_pct"] != ""]
        row["cpu_pct"] = sum(values) / len(values) if values else ""
        for name in ("sesiones", "transcoding"):
            row[name] = max(r[name] for r in rows)
        expected.append(row)
    assert db.query_downsampled(1_000 / 60, 3) == (expected or raw)
