import json

import pytest

from watchtower.cli import main


@pytest.fixture
def home(tmp_path):
    return str(tmp_path / "library")


def run(home, *argv):
    return main(["--home", home, *argv])


def test_init_creates_the_library_and_inbox(home, capsys):
    assert run(home, "init") == 0
    assert run(home, "sources") == 0
    assert "any:inbox:inbox" in capsys.readouterr().out


def test_add_url_dedupes_across_link_shapes(home, capsys):
    run(home, "init")
    run(home, "add-url",
        "https://www.instagram.com/reel/Db1USzsMNnZ/?igsh=x",
        "https://www.instagram.com/reel/Db1USzsMNnZ/")
    assert "1 added, 1 skipped" in capsys.readouterr().out


def test_add_url_reports_unsupported_links_without_failing(home, capsys):
    run(home, "init")
    assert run(home, "add-url", "https://example.com/nope") == 0
    assert "0 added, 1 skipped" in capsys.readouterr().out


def test_analyze_then_queue_then_ingest(home, capsys, reel_markdown, tmp_path):
    run(home, "init")
    run(home, "add-url", "https://www.instagram.com/reel/Db1USzsMNnZ/")
    run(home, "analyze")
    run(home, "queue")
    assert "vidiq_watch_shortform_content" in capsys.readouterr().out

    walkthrough = tmp_path / "w.md"
    walkthrough.write_text(reel_markdown, encoding="utf-8")
    assert run(home, "ingest", "--key", "instagram:Db1USzsMNnZ",
               "--markdown-file", str(walkthrough)) == 0
    assert "7 beats, contrarian hook" in capsys.readouterr().out

    run(home, "queue")
    assert "queue is empty" in capsys.readouterr().out


def test_ingest_from_a_vidiq_payload_infers_the_key(home, capsys, reel_markdown, tmp_path):
    run(home, "init")
    run(home, "add-url", "https://www.instagram.com/reel/Db1USzsMNnZ/")
    payload = tmp_path / "job.json"
    payload.write_text(json.dumps({
        "status": "completed",
        "result": {"platform": "instagram", "contentId": "Db1USzsMNnZ",
                   "analysisText": reel_markdown, "durationSeconds": 66.08},
    }), encoding="utf-8")
    assert run(home, "ingest", "--vidiq-json", str(payload)) == 0
    assert "ingested instagram:Db1USzsMNnZ" in capsys.readouterr().out


def test_ingest_of_an_untracked_key_fails_cleanly(home, capsys, tmp_path):
    run(home, "init")
    walkthrough = tmp_path / "w.md"
    walkthrough.write_text("### Scene 1: X\n", encoding="utf-8")
    assert run(home, "ingest", "--key", "youtube:zzzzzzzzzzz",
               "--markdown-file", str(walkthrough)) == 1
    assert "not in the library" in capsys.readouterr().err


def test_status_and_playbook_render(home, capsys, reel_markdown, tmp_path):
    run(home, "init")
    run(home, "add-url", "https://www.instagram.com/reel/Db1USzsMNnZ/")
    walkthrough = tmp_path / "w.md"
    walkthrough.write_text(reel_markdown, encoding="utf-8")
    run(home, "ingest", "--key", "instagram:Db1USzsMNnZ", "--markdown-file", str(walkthrough))
    capsys.readouterr()

    run(home, "status")
    stats = json.loads(capsys.readouterr().out)
    assert stats["lessons"] == 1 and stats["queue"] == 0

    run(home, "playbook")
    assert "contrarian" in capsys.readouterr().out


def test_show_prints_lesson_json_and_raw_markdown(home, capsys, reel_markdown, tmp_path):
    run(home, "init")
    run(home, "add-url", "https://www.instagram.com/reel/Db1USzsMNnZ/")
    walkthrough = tmp_path / "w.md"
    walkthrough.write_text(reel_markdown, encoding="utf-8")
    run(home, "ingest", "--key", "instagram:Db1USzsMNnZ", "--markdown-file", str(walkthrough))
    capsys.readouterr()

    run(home, "show", "instagram:Db1USzsMNnZ")
    assert json.loads(capsys.readouterr().out)["hook_type"] == "contrarian"
    run(home, "show", "instagram:Db1USzsMNnZ", "--markdown")
    assert "### Scene 1" in capsys.readouterr().out


def test_add_and_remove_a_source(home, capsys):
    run(home, "init")
    run(home, "add-source", "instagram", "handle", "bradautomates")
    run(home, "sources")
    assert "instagram:handle:bradautomates" in capsys.readouterr().out
    assert run(home, "remove-source", "instagram:handle:bradautomates") == 0
    assert run(home, "remove-source", "instagram:handle:bradautomates") == 1


def test_run_cycle_is_json_serialisable(home, capsys):
    run(home, "init")
    run(home, "add-url", "https://www.instagram.com/reel/Db1USzsMNnZ/")
    capsys.readouterr()
    assert run(home, "--json", "run") == 0
    report = json.loads(capsys.readouterr().out)
    assert report["pending"] == 1


def test_export_then_import_on_a_second_machine(home, tmp_path, capsys, reel_markdown):
    run(home, "init")
    run(home, "add-url", "https://www.instagram.com/reel/Db1USzsMNnZ/")
    walkthrough = tmp_path / "w.md"
    walkthrough.write_text(reel_markdown, encoding="utf-8")
    run(home, "ingest", "--key", "instagram:Db1USzsMNnZ", "--markdown-file", str(walkthrough))
    capsys.readouterr()

    snapshot = tmp_path / "library.json"
    assert run(home, "export", "--out", str(snapshot)) == 0
    assert "1 lesson(s)" in capsys.readouterr().out

    other = str(tmp_path / "other-machine")
    run(other, "init")
    capsys.readouterr()
    assert run(other, "import", str(snapshot)) == 0
    assert "imported 1 item(s)" in capsys.readouterr().out

    run(other, "playbook")
    assert "contrarian" in capsys.readouterr().out


def test_import_of_a_missing_snapshot_fails_cleanly(home, capsys, tmp_path):
    run(home, "init")
    assert run(home, "import", str(tmp_path / "nope.json")) == 1
    assert "no such snapshot" in capsys.readouterr().err
