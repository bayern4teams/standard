import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "contract" / "p2_s06"))
from p2_s06_world import OFFLINE_PROGRAM, SocketForward, planted, run_offline  # noqa: E402

PROBE = OFFLINE_PROGRAM.split("import psycopg")[0] + (
    "import psycopg\n"
    "ref = psycopg.connect(host=sys.argv[2], dbname='stdref', user='std_app', "
    "password=os.environ['PGPASSWORD'], autocommit=True)\n"
    "print('COUNT=' + str(ref.execute('select count(*) from ref.entity where entity_id = any(%s)', "
    "[json.loads(sys.argv[3])]).fetchone()[0]))\n"
)


def test_probe_plumbing(refdb, tmp_path):
    d = tmp_path / "s"
    d.mkdir()
    fw = SocketForward(d, refdb.host, refdb.port)
    try:
        with planted(refdb) as p:
            code, logs, mode = run_offline(refdb, d, p.ids, PROBE)
    finally:
        fw.close()
    assert (code, mode) == (0, "none"), logs[-2000:]
    assert "NETWORK=none" in logs and f"COUNT={len(p.ids)}" in logs, logs


def test_probe_client(tmp_path):
    from p2_s06_world import embed_client, model_server

    s = model_server(lambda m, p, b: (500, {"e": 1}))
    try:
        c = embed_client(tmp_path, s.url)
        assert c.health("embed") is False
        assert type(c).__name__ == "ModelClient"
    finally:
        s.close()
