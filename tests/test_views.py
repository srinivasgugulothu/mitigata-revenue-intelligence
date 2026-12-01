import pytest


@pytest.fixture(scope="module")
def built_dir(synth_db, tmp_path_factory):
    from django.conf import settings as s

    out = tmp_path_factory.mktemp("views")
    old = s.DATABASES["default"]["NAME"], s.OUTPUT_DIR
    s.DATABASES["default"]["NAME"], s.OUTPUT_DIR = str(synth_db), out
    try:
        from core.services import build_outputs

        build_outputs(out_dir=out)
    finally:
        s.DATABASES["default"]["NAME"], s.OUTPUT_DIR = old
    return out


@pytest.fixture
def results_dir(built_dir, settings):
    settings.OUTPUT_DIR = built_dir
    return built_dir


@pytest.mark.parametrize("url", ["/", "/reconciliation/", "/kpis/", "/forecast/", "/capacity/", "/accounts/",
                                 "/accounts/?motion=linkedin", "/accounts/?motion=outbound_calling", "/quality/",
                                 "/downloads/"])
def test_pages_render_with_banner(client, results_dir, url):
    r = client.get(url)
    assert r.status_code == 200
    assert b"DATA MODE: SYNTHETIC" in r.content


def test_download_allowlist(client, results_dir):
    assert client.get("/download/board_deck_synthetic.pdf").status_code == 200
    assert client.get("/download/../revintel/settings.py").status_code == 404
    assert client.get("/download/results.json").status_code == 404


def test_empty_state(client, tmp_path, settings):
    settings.OUTPUT_DIR = tmp_path
    r = client.get("/")
    assert r.status_code == 200 and b"No results yet" in r.content
