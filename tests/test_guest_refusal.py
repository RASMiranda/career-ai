"""A scan-only guest profile cannot reach any apply path (issue #170, owner ruling 1).

Scan-only means ``application_submission.apply_allowed`` is not exactly the boolean true in the profile's
authorization.yaml. Every profile id, address and key here is a synthetic fixture.
"""

import json

import pytest
import yaml

from jobscan.apply import authz, cli, policy
from jobscan.apply.queue import Queue
from jobscan.blacklist import Blacklist
from profile_helpers import write_apply_config, write_profile

KEY = "aaaa1111bbbb2222"
APPLICANT = {"first_name": "Test", "last_name": "Person", "email": "test@example.test"}
ON = {"master_switch": True, "acknowledged_on": "2026-10-15"}

# Every way a guest can look: no flag, false, a string, a number, a malformed section, no section.
GUEST_SUBMISSIONS = {
    "missing": {**ON},
    "false": {"apply_allowed": False, **ON},
    "string_true": {"apply_allowed": "true", **ON},
    "one": {"apply_allowed": 1, **ON},
    "none": {"apply_allowed": None, **ON},
}


def build(root, submission, mode="auto", seed=True):
    """One profile ``g`` with an approved item in its queue, and the given application_submission."""
    (root / "config.yaml").write_text(yaml.safe_dump({"blacklist": {"companies": []}}), encoding="utf-8")
    write_profile(root, "g", {"applicant": APPLICANT})
    write_apply_config(root, "g", {"mode": mode, "delay_seconds": 0})
    auth = {"active": True}
    if submission is not None:
        auth["application_submission"] = submission
    (root / "profiles/g/authorization.yaml").write_text(yaml.safe_dump(auth), encoding="utf-8")
    if seed:
        q = Queue(root, "g")
        q.add(KEY, {"profile": "g", "title": "Java Lead", "company": "Acme", "url": "https://jobs.lever.co/acme/1",
                    "fit": 90, "tier": "core", "confidence": "high", "source": "s", "cv": "",
                    "status": "approved", "approval": "policy"})
        q.save()
    return ["--data", str(root)]


def queue_bytes(root):
    path = root / "profiles/g/applications/queue.json"
    return path.read_bytes() if path.exists() else None


def forbid_browser(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("an adapter was reached for a scan-only profile")
    monkeypatch.setattr(cli, "pick_adapter", boom)


def commands(tmp_path):
    return [
        ["run"], ["run", "--mode", "assisted"], ["run", "--mode", "auto"], ["run", "--dry-run"],
        ["run", "--profile", "g"],
        ["questions", "list"], ["questions", "approve", "--all"], ["questions", "reject", "k1"],
        ["questions", "set", "k1", "my words"], ["questions", "prepare", "--work", str(tmp_path / "w")],
        ["approve", KEY[:6]], ["skip", KEY[:6]], ["done", KEY[:6]],
        ["track", KEY[:6], "--status", "replied"], ["followed-up", KEY[:6]],
    ]


def test_the_flag_is_true_only_for_the_boolean_true():
    assert authz.apply_allowed({"application_submission": {"apply_allowed": True}}) is True
    assert authz.scan_only({"application_submission": {"apply_allowed": True}}) is False
    for sub in GUEST_SUBMISSIONS.values():
        assert authz.apply_allowed({"application_submission": sub}) is False
    for auth in ({}, None, {"application_submission": None}, {"application_submission": "yes"},
                 {"application_submission": ["apply_allowed"]}):
        assert authz.apply_allowed(auth) is False and authz.scan_only(auth) is True


@pytest.mark.parametrize("name", list(GUEST_SUBMISSIONS))
def test_every_apply_command_refuses_a_scan_only_profile(tmp_path, monkeypatch, capsys, name):
    base = build(tmp_path, GUEST_SUBMISSIONS[name])
    forbid_browser(monkeypatch)
    before = queue_bytes(tmp_path)
    for cmd in commands(tmp_path):
        assert cli.main([*base, *cmd]) == 2, cmd
        assert "scan-only" in capsys.readouterr().err, cmd
    assert queue_bytes(tmp_path) == before                          # nothing written
    assert not (tmp_path / "w").exists()                            # questions prepare never started


def test_a_section_missing_or_malformed_is_scan_only_too(tmp_path, monkeypatch, capsys):
    forbid_browser(monkeypatch)
    for submission in (None, "yes", ["apply_allowed"]):
        base = build(tmp_path, submission)
        assert cli.main([*base, "run"]) == 2
        assert "scan-only" in capsys.readouterr().err


@pytest.mark.parametrize("mode", ["off", "manual", "assisted", "auto"])
def test_refusal_does_not_depend_on_the_apply_mode(tmp_path, monkeypatch, capsys, mode):
    base = build(tmp_path, {**ON, "adapters": {"linkedin_easy_apply": {"mode": "auto", "enabled": True}}}, mode=mode)
    forbid_browser(monkeypatch)
    assert cli.main([*base, "run"]) == 2                             # off and manual would otherwise return 0
    assert "scan-only" in capsys.readouterr().err


def test_master_switch_and_auto_settings_alone_never_enable_a_guest(tmp_path, monkeypatch, capsys):
    submission = {**ON, "adapters": {"linkedin_easy_apply": {"mode": "auto", "enabled": True}},
                  "allow_auto_submit": True}
    base = build(tmp_path, submission)
    forbid_browser(monkeypatch)
    assert authz.master_switch_on({"application_submission": submission}) is True
    assert cli.main([*base, "run", "--mode", "auto"]) == 2
    assert "scan-only" in capsys.readouterr().err


def test_a_guest_run_loads_no_applicant_and_touches_no_log(tmp_path, monkeypatch):
    base = build(tmp_path, GUEST_SUBMISSIONS["missing"])
    monkeypatch.setattr(cli, "_known_applicants", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("applicant details were read for a scan-only profile")))
    assert cli.main([*base, "run"]) == 2
    assert not (tmp_path / "profiles/g/logs").exists()


def test_the_owner_profile_with_the_flag_still_runs(tmp_path, monkeypatch, capsys):
    base = build(tmp_path, {"apply_allowed": True}, mode="manual")
    assert cli.main([*base, "run"]) == 0                             # manual mode: nothing to run, not refused
    assert "scan-only" not in capsys.readouterr().err
    assert cli.main([*base, "skip", KEY[:6]]) == 0
    assert Queue(tmp_path, "g").items[KEY]["status"] == "skipped"


def test_enqueue_never_queues_a_row_of_a_scan_only_profile(tmp_path, capsys):
    base = build(tmp_path, GUEST_SUBMISSIONS["false"], mode="auto", seed=False)
    cands = {"candidates": [{"candidate_key": KEY, "profile": "g", "source": "s", "title": "Java Lead",
                             "company": "Acme", "url": "https://jobs.lever.co/acme/1"}]}
    decs = [{"candidate_key": KEY, "fit": 95, "tier": "core", "confidence": "high", "disposition": "email",
             "why": "w", "cv": ""}]
    (tmp_path / "c.json").write_text(json.dumps(cands), encoding="utf-8")
    (tmp_path / "d.json").write_text(json.dumps(decs), encoding="utf-8")
    assert cli.main([*base, "enqueue", "--candidates", str(tmp_path / "c.json"),
                     "--decisions", str(tmp_path / "d.json")]) == 0   # the scan itself carries on
    assert "scan-only" in capsys.readouterr().out
    assert Queue(tmp_path, "g").items == {}


def test_policy_never_gives_a_scan_only_profile_an_approvable_status(tmp_path):
    acfg = policy.apply_cfg({"profiles": [{"id": "g", "apply_config": {"mode": "auto"}}]}, "g")
    item = {"title": "Java Lead", "company": "Acme", "url": "https://jobs.lever.co/acme/1",
            "fit": 99, "tier": "core", "confidence": "high"}
    auth = {"application_submission": {**ON}}
    status, notes = policy.initial_status(item, acfg, auth, Queue(tmp_path, "g"), Blacklist([]))
    assert status == "skipped" and any("scan-only" in n for n in notes)
    auth["application_submission"]["apply_allowed"] = True
    assert policy.initial_status(item, acfg, auth, Queue(tmp_path, "g"), Blacklist([]))[0] == "approved"


def test_summary_stays_readable_for_a_guest(tmp_path, capsys):
    base = build(tmp_path, GUEST_SUBMISSIONS["missing"], seed=False)
    assert cli.main([*base, "summary"]) == 0
