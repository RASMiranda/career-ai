"""PR 2 of issue #170 (#175): ``pipeline --all``, the shared budget and the guest caps. Synthetic data."""

import json

import pytest
import yaml

from jobscan import decide, guest, pipeline, triage
from jobscan.apply.queue import Queue
from jobscan.config import load_config
from jobscan.state import Budget
from profile_helpers import write_profile
from test_pipeline import cand, git, make_repo, write_candidates


def add_profile(data, pid, auth, **profile):
    write_profile(data, pid, {"notify": {"email": [f"{pid}@mail.test"]}, **profile})
    (data / f"profiles/{pid}/01-knowledge").mkdir(parents=True, exist_ok=True)
    (data / f"profiles/{pid}/01-knowledge/05-job-match.md").write_text("x")
    (data / f"profiles/{pid}/authorization.yaml").write_text(yaml.safe_dump(auth))


def repo(tmp_path, guest_auth=None):
    """Owner ``p`` (apply_allowed) and guest ``a``, whose id sorts first."""
    data = make_repo(tmp_path)
    add_profile(data, "p", {"active": True, "application_submission": {"apply_allowed": True}})
    add_profile(data, "a", guest_auth or {"active": True})
    git(data, "add", "-A"); git(data, "commit", "-qm", "two"); git(data, "push", "-q", "origin", "main")
    return data


@pytest.fixture
def collected(monkeypatch):
    """Fake collect: one candidate per profile, titled with that profile's marker."""
    calls = []

    def fake(argv):
        pid = argv[argv.index("--profile") + 1]
        out = pipeline.Path(argv[argv.index("--out") + 1])
        calls.append((pid, out.parent.name))
        write_candidates(out.parent, [{**cand(f"key-{pid}", f"Engineer MARK-{pid}"), "profile": pid}])
        return 0

    monkeypatch.setattr(pipeline.collect, "main", fake)
    return calls


def run(cmd, data, work):
    return pipeline.main([cmd, "--all", "--data", str(data), "--work", str(work)])


def score(work, pid):
    (work / pid / "decisions.json").write_text(json.dumps([
        {"candidate_key": f"key-{pid}", "fit": 90, "tier": "core", "confidence": "high",
         "disposition": "email", "why": "match", "cv": ""}]))


def commits(data):
    return git(data, "log", "--oneline").count("\n")


def test_each_profile_runs_in_its_own_folder_owner_first_and_commits_once(tmp_path, collected, capsys):
    data, work = repo(tmp_path), tmp_path / "work"
    assert run("prepare", data, work) == 0
    assert collected == [("p", "p"), ("a", "a")]
    score(work, "p"); score(work, "a")
    before = commits(data)
    capsys.readouterr()
    assert run("finish", data, work) == 0
    out = capsys.readouterr().out
    assert commits(data) == before                               # nothing committed before the send
    assert "[p] to p@mail.test" in out and "[a] to a@mail.test" in out
    for pid, other in (("p", "a"), ("a", "p")):
        body = (work / pid / f"out/email-{pid}.html").read_text()
        assert f"MARK-{pid}" in body and f"MARK-{other}" not in body and f"{other}@mail.test" not in body
        assert not (work / pid / f"out/email-{other}.html").exists()
    assert run("commit", data, work) == 0
    assert commits(data) == before + 1
    assert (data / "profiles/a/state/job-scan-seen.json").is_file()
    assert not Queue(data, "a").items and Queue(data, "p").items     # a guest is never queued


def test_a_failed_profile_does_not_stop_the_others_and_is_not_published(tmp_path, collected, capsys):
    data, work = repo(tmp_path), tmp_path / "work"
    assert run("prepare", data, work) == 0
    score(work, "p")                                             # the guest's candidate is never decided
    capsys.readouterr()
    assert run("finish", data, work) == 1
    out = capsys.readouterr().out
    assert "FAILED a" in out and "[p] to p@mail.test" in out and "[a]" not in out
    assert run("commit", data, work) == 1
    tracked = git(data, "ls-files")
    assert "profiles/p/state/job-scan-seen.json" in tracked and "profiles/a/state/job-scan-seen.json" not in tracked


def test_a_failed_profile_still_commits_its_budget_file_but_not_its_seen_set(tmp_path, collected):
    data, work = repo(tmp_path), tmp_path / "work"
    assert run("prepare", data, work) == 0
    spent = data / "profiles/a/state/job-scan-budget.json"
    spent.parent.mkdir(parents=True, exist_ok=True)
    spent.write_text("{}")                                       # requests it already spent still count
    score(work, "p")
    assert run("finish", data, work) == 1 and run("commit", data, work) == 1
    tracked = git(data, "ls-files")
    assert "profiles/a/state/job-scan-budget.json" in tracked
    assert "profiles/a/state/job-scan-seen.json" not in tracked


def test_a_profile_whose_persist_failed_does_not_count_in_the_commit_message(tmp_path, collected, monkeypatch):
    data, work = repo(tmp_path), tmp_path / "work"
    assert run("prepare", data, work) == 0
    score(work, "p"); score(work, "a")
    assert run("finish", data, work) == 0
    real = pipeline._persist
    monkeypatch.setattr(pipeline, "_persist", lambda root, w, pid: 1 if pid == "a" else real(root, w, pid))
    assert run("commit", data, work) == 1
    assert git(data, "log", "-1", "--format=%s").strip() == "job-scan 2026-10-05: 1 new"


@pytest.mark.parametrize("share", [10, ["jsearch"], {"jsearch": -1}, {"jsearch": "2"}, {"jsearch": True}])
def test_a_malformed_guest_budget_share_is_a_config_error(tmp_path, capsys, share):
    from jobscan import collect
    data = repo(tmp_path)
    add_profile(data, "a", {"active": True}, budget_share=share)
    assert collect.main(["--data", str(data), "--profile", "a", "--out", str(tmp_path / "c.json")]) == 2
    assert "budget_share" in capsys.readouterr().err


def test_nothing_to_score_still_ends_with_one_commit(tmp_path, monkeypatch, capsys):
    data, work = repo(tmp_path), tmp_path / "work"
    monkeypatch.setattr(pipeline.collect, "main", lambda argv: write_candidates(
        pipeline.Path(argv[argv.index("--out") + 1]).parent, []) or 0)
    before = commits(data)
    assert run("prepare", data, work) == 0 and run("finish", data, work) == 0
    assert "No email to send" in capsys.readouterr().out and commits(data) == before
    assert run("commit", data, work) == 0


def test_an_inactive_profile_is_skipped_without_error(tmp_path, collected, capsys):
    data, work = repo(tmp_path, guest_auth={"active": False}), tmp_path / "work"
    assert run("prepare", data, work) == 0
    assert collected == [("p", "p")] and "skipped a" in capsys.readouterr().out


def test_a_second_guest_is_refused(tmp_path, collected, capsys):
    data, work = repo(tmp_path), tmp_path / "work"
    add_profile(data, "b", {"active": True})
    assert run("prepare", data, work) == 1
    assert [p for p, _ in collected] == ["p", "a"]
    assert "FAILED b: a second guest" in capsys.readouterr().out


def test_all_and_profile_cannot_be_combined(tmp_path):
    with pytest.raises(SystemExit):
        pipeline.main(["prepare", "--all", "--profile", "p", "--data", str(tmp_path)])


def test_a_single_profile_is_never_a_guest(tmp_path):
    assert guest.guests(make_repo(tmp_path)) == set()


def test_guest_scoring_is_clamped_whatever_its_profile_says(tmp_path):
    data = repo(tmp_path)
    add_profile(data, "a", {"active": True}, prefilter={"max_to_score": 100})
    cands = [{**cand(f"k{i}", "Engineer"), "profile": "a"} for i in range(30)]
    _, scored, deferred = triage.triage({"candidates": cands}, load_config(data), guest.guests(data))
    assert len(scored) == guest.MAX_TO_SCORE and len(deferred) == 10


def test_the_monthly_limit_is_shared_and_a_guest_gets_nothing_by_default(tmp_path):
    data = repo(tmp_path)
    owner = Budget(data, {"jsearch": 10}, "p")
    owner.spend("jsearch", 7); owner.save()
    assert Budget(data, {"jsearch": 10}, "a").remaining("jsearch") == 3
    assert Budget(data, {"jsearch": 10}, "a", share={}).remaining("jsearch") == 0
    assert Budget(data, {}, "a", share={}, keyed=("adzuna",)).remaining("adzuna") == 0
    assert Budget(data, {}, "a", share={}, keyed=("adzuna",)).remaining("remoteok") > 0
    assert Budget(data, {"jsearch": 10}, "a", share={"jsearch": 2}).remaining("jsearch") == 2
    assert Budget(data, {"jsearch": 8}, "a", share={"jsearch": 5}).remaining("jsearch") == 1


def test_stop_reason_tells_a_guest_share_from_a_spent_pool(tmp_path):
    data = repo(tmp_path)
    owner = Budget(data, {"jsearch": 10}, "p")
    owner.spend("jsearch", 7); owner.save()
    assert Budget(data, {"jsearch": 10}, "a", share={}).stop_reason("jsearch") == "budget share 0"
    used = Budget(data, {"jsearch": 10}, "a", share={"jsearch": 2})
    used.spend("jsearch", 2)
    assert used.stop_reason("jsearch") == "guest budget share used"
    owner.spend("jsearch", 3); owner.save()
    assert Budget(data, {"jsearch": 10}, "a", share={"jsearch": 5}).stop_reason("jsearch") == "monthly budget exhausted"
    assert Budget(data, {"jsearch": 10}, "p").stop_reason("jsearch") == "monthly budget exhausted"


def test_decide_find_picks_the_profile_that_holds_the_job(tmp_path, capsys):
    data = repo(tmp_path)
    queue = Queue(data, "p")
    queue.items["76eee1ca00"] = {"title": "T", "company": "C", "status": "queued", "profile": "p"}
    queue.save()
    assert decide.main(["--data", str(data), "--title", "done 76eee1ca", "--find"]) == 0
    assert Queue(data, "p").items["76eee1ca00"]["status"] == "done"
    assert decide.main(["--data", str(data), "--title", "done 00000000", "--find"]) == 2
