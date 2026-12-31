from datetime import date

import pytest

from jobscan import applylog


@pytest.fixture
def log(tmp_path):
    return tmp_path / "profiles" / "p" / "apply" / "log.csv"


def add(log, **kw):
    base = {"site": "glassdoor", "employer": "Acme", "role": "Dev", "job_id": "1", "status": "CANDIDATE",
            "when": "2026-06-01"}
    base.update(kw)
    return applylog.append(log, **base)


def test_missing_file_is_empty_and_append_writes_header(log):
    assert applylog.read(log) == []
    add(log, job_id="42", status="SUBMITTED")
    assert log.read_text(encoding="utf-8").splitlines()[0] == "date,site,employer,role,job_id,status"
    assert applylog.read(log) == [{"date": "2026-06-01", "site": "glassdoor", "employer": "Acme",
                                   "role": "Dev", "job_id": "42", "status": "SUBMITTED"}]


def test_comment_lines_are_kept_but_not_read(log):
    log.parent.mkdir(parents=True)
    log.write_text("# TODO-RUI: batch 1 rows are elsewhere\n"
                   "date,site,employer,role,job_id,status\n"
                   "# another note\n"
                   "2026-06-01,glassdoor,Acme,Dev,7,SKIPPED\n", encoding="utf-8")
    add(log, job_id="8", status="BLOCKED")
    text = log.read_text(encoding="utf-8")
    assert text.startswith("# TODO-RUI")
    assert [r["job_id"] for r in applylog.read(log)] == ["7", "8"]


def test_appends_after_a_file_with_no_trailing_newline(log):
    log.parent.mkdir(parents=True)
    log.write_text("date,site,employer,role,job_id,status\n2026-06-01,glassdoor,Acme,Dev,7,SKIPPED",
                   encoding="utf-8")
    add(log, job_id="8")
    assert [r["job_id"] for r in applylog.read(log)] == ["7", "8"]


def test_rejects_unknown_status_and_bad_header(log, tmp_path):
    with pytest.raises(applylog.ApplyLogError):
        add(log, status="DONE")
    bad = tmp_path / "bad.csv"
    bad.write_text("when,site,job\n", encoding="utf-8")
    with pytest.raises(applylog.ApplyLogError):
        applylog.read(bad)


def test_rejects_unknown_status_on_read(tmp_path):
    p = tmp_path / "log.csv"
    p.write_text("date,site,employer,role,job_id,status\n2026-06-01,x,Acme,Dev,1,WHATEVER\n",
                 encoding="utf-8")
    with pytest.raises(applylog.ApplyLogError):
        applylog.read(p)


def test_is_duplicate_matches_site_and_job_id_whatever_the_status(log):
    add(log, site="glassdoor", job_id="1010295439487", status="SKIPPED")
    assert applylog.is_duplicate(log, "glassdoor", "1010295439487")
    assert applylog.is_duplicate(log, " Glassdoor ", "1010295439487")
    assert not applylog.is_duplicate(log, "linkedin", "1010295439487")
    assert not applylog.is_duplicate(log, "glassdoor", "1010295439488")


def test_employer_applied_recently_counts_only_applied_statuses_inside_the_window(log):
    today = date(2026, 11, 5)
    add(log, employer="Agoda Co.", when="2026-06-01", status="SUBMITTED")   # 157 days: inside 180
    add(log, employer="Old Corp", when="2026-01-01", status="SUBMITTED")    # outside
    add(log, employer="Skipped Ltd", when="2026-10-01", status="SKIPPED")   # not applied
    add(log, employer="Candidate SA", when="2026-10-01", status="CANDIDATE")
    assert applylog.employer_applied_recently(log, "Agoda", today=today)    # canon ignores "Co."
    assert applylog.employer_applied_recently(log, "AGODA", today=today)
    assert not applylog.employer_applied_recently(log, "Old Corp", today=today)
    assert not applylog.employer_applied_recently(log, "Skipped Ltd", today=today)
    assert not applylog.employer_applied_recently(log, "Candidate SA", today=today)
    assert not applylog.employer_applied_recently(log, "Nobody", today=today)
    assert not applylog.employer_applied_recently(log, "", today=today)


def test_blank_date_counts_as_recent_so_an_employer_is_not_applied_to_twice(log):
    log.parent.mkdir(parents=True)
    log.write_text("date,site,employer,role,job_id,status\n,TODO,DMG,TODO,1010304969193,SUBMITTED\n",
                   encoding="utf-8")
    assert applylog.employer_applied_recently(log, "DMG", today=date(2030, 1, 1))


def test_window_edges_and_bad_dates(log):
    add(log, employer="Edge Co", when="2026-05-09", status="SUBMITTED")   # exactly 180 days before
    assert applylog.employer_applied_recently(log, "Edge Co", today=date(2026, 11, 5))
    with pytest.raises(applylog.ApplyLogError):
        add(log, employer="Bad Co", when="5 Nov 2026", status="SUBMITTED")


def test_csv_and_jsonl_vocabularies_agree_where_they_overlap():
    from jobscan import bank
    assert set(applylog.STATUSES) <= set(bank.STATUSES)
    assert set(bank.STATUSES) == set(applylog.APPLY_STATUSES)
    assert set(applylog.APPLY_STATUSES) - set(applylog.STATUSES) == {"STAGED", "CLOSED"}
    assert set(applylog.APPLIED) <= set(applylog.STATUSES)


def test_already_applied_is_valid_in_the_csv(log):
    assert add(log, status="ALREADY_APPLIED")["status"] == "ALREADY_APPLIED"
    assert applylog.read(log)[0]["status"] == "ALREADY_APPLIED"
    for bad in ("STAGED", "CLOSED"):
        with pytest.raises(applylog.ApplyLogError):
            add(log, job_id="2", status=bad)


# ---- CLI: upsert / outcome / check (ADR-050) ----

import json
from profile_helpers import ensure_profile

HEADER = "date,site,employer,role,job_id,status"


def run(*argv):
    return applylog.main(list(argv))


def up(path, **kw):
    base = dict(date="2026-11-12", site="example", employer="Example", role="Engineer", job_id="abc",
                status="SUBMITTED")
    base.update(kw)
    args = ["upsert", "--log", str(path)]
    for k, v in base.items():
        args += ["--" + k.replace("_", "-"), v]
    return run(*args)


def test_upsert_appends_and_keeps_header_and_comments_byte_identical(tmp_path):
    p = tmp_path / "log.csv"
    original = f"# TODO note\n{HEADER}\n# another comment\n2026-11-01,example,Acme,Dev,1,SKIPPED\n"
    p.write_bytes(original.encode())
    assert up(p) == 0
    text = p.read_bytes().decode()
    assert text.startswith(original)
    assert text.endswith("2026-11-12,example,Example,Engineer,abc,SUBMITTED\n")
    assert len(text.splitlines()) == len(original.splitlines()) + 1


def test_upsert_replaces_exactly_that_line_and_keeps_crlf(tmp_path):
    p = tmp_path / "log.csv"
    lines = [HEADER, "# c", "2026-11-01,example,Acme,Dev,1,CANDIDATE", "2026-11-02,example,Other,Dev,abc,CANDIDATE",
             "2026-11-03,other,Z,Dev,abc,SKIPPED"]
    p.write_bytes(("\r\n".join(lines) + "\r\n").encode())
    assert up(p) == 0
    out = p.read_bytes().decode().split("\r\n")
    assert out[:3] == lines[:3] and out[4] == lines[4]
    assert out[3] == "2026-11-12,example,Example,Engineer,abc,SUBMITTED"
    assert len(out) == len(lines) + 1  # trailing empty piece
    assert "\r\n" in p.read_bytes().decode() and "\n" not in p.read_bytes().decode().replace("\r\n", "")


def test_upsert_quotes_commas_and_read_returns_them_intact(tmp_path):
    p = tmp_path / "log.csv"
    assert up(p, role="Engineer, Java") == 0
    assert up(p, role="Engineer, Java") == 0
    assert '"Engineer, Java"' in p.read_text()
    rows = applylog.read(p)
    assert len(rows) == 1 and rows[0]["role"] == "Engineer, Java"


def test_check_reports_pipe_row_number(tmp_path, capsys):
    p = tmp_path / "log.csv"
    p.write_text(f"{HEADER}\n2026-11-01,example,Acme,Dev,1,SKIPPED\n2026-11-12 | example | Acme | Dev | 2 | SUBMITTED\n")
    assert run("check", "--log", str(p)) == 2
    assert "row 2" in capsys.readouterr().err


def test_check_ok(tmp_path, capsys):
    p = tmp_path / "log.csv"
    up(p)
    capsys.readouterr()
    assert run("check", "--log", str(p)) == 0
    assert "ok, 1 rows" in capsys.readouterr().out


@pytest.mark.parametrize("kw", [{"status": "DONE"}, {"date": "12/11/2026"}, {"site": "SmartRecruiters"}])
def test_upsert_invalid_exits_2_and_leaves_file_unchanged(tmp_path, kw):
    p = tmp_path / "log.csv"
    up(p, job_id="keep")
    before = p.read_bytes()
    assert up(p, **kw) == 2
    assert p.read_bytes() == before


def test_upsert_invalid_does_not_create_file(tmp_path):
    p = tmp_path / "log.csv"
    assert up(p, status="DONE") == 2
    assert not p.exists()


def test_outcome_writes_redacted_jsonl_line(tmp_path):
    ensure_profile(tmp_path)
    assert run("outcome", "--data", str(tmp_path), "--site", "example", "--job-id", "abc", "--employer", "Example",
               "--role", "see https://example.com/ok?token=SECRET#f", "--status", "SUBMITTED",
               "--ts", "2026-11-12", "--verified-by", "confirmation_url") == 0
    f = tmp_path / "profiles" / "p" / "logs" / "apply" / "example-2026-11-12.jsonl"
    lines = f.read_text().splitlines()
    assert len(lines) == 1
    d = json.loads(lines[0])
    assert d["verified_by"] == "confirmation_url" and "SECRET" not in lines[0] and d["role"].endswith("/ok")


def test_outcome_unknown_verifier_exits_2(tmp_path):
    with pytest.raises(SystemExit) as e:
        run("outcome", "--data", str(tmp_path), "--site", "example", "--job-id", "abc", "--employer", "E",
            "--role", "R", "--status", "SUBMITTED", "--ts", "2026-11-12", "--verified-by", "foo")
    assert e.value.code == 2
    assert not (tmp_path / "profiles" / "p" / "logs").exists()


# ---- batch / check hardening (ADR-053). Fake employers, fake job IDs; no ID-shaped literals ----

BATCH_HEADER = "date,site,employer,role,job_id,status,verified_by,ts"
ROW_A = "2026-11-11,greenhouse,Acme Labs,Software Engineer,1000001,SUBMITTED,confirmation_url,2026-11-11"
ROW_B = "2026-11-12,greenhouse,Beta Works,Tech Lead,1000002,BLOCKED,,2026-11-12"
# Built at run time so the test file never holds a formatted CPF.
FAKE_CPF = "-".join([".".join(["111", "222", "333"]), "44"])
FAKE_DOC_DIGITS = "1" * 11


def make_data(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    ensure_profile(data)
    return data


def write_rows(path, *lines):
    path.write_text("\n".join([BATCH_HEADER, *lines]) + "\n", encoding="utf-8")


def batch(data, rows, capsys=None):
    return run("batch", "--log", str(data / "profiles" / "p" / "apply" / "log.csv"), "--data", str(data), "--file", str(rows))


def test_batch_writes_log_rows_and_jsonl_outcomes(tmp_path, capsys):
    ensure_profile(tmp_path)
    data = make_data(tmp_path)
    rows = tmp_path / "rows.csv"
    write_rows(rows, ROW_A, ROW_B)
    assert batch(data, rows) == 0
    out = capsys.readouterr().out
    assert "2 new, 0 updated, 0 unchanged" in out
    log = (data / "profiles" / "p" / "apply" / "log.csv").read_text(encoding="utf-8").splitlines()
    assert log[0] == "date,site,employer,role,job_id,status"
    assert log[1] == "2026-11-11,greenhouse,Acme Labs,Software Engineer,1000001,SUBMITTED"
    assert log[2] == "2026-11-12,greenhouse,Beta Works,Tech Lead,1000002,BLOCKED"
    recs = [json.loads(x) for x in (data / "profiles" / "p" / "logs" / "apply" / "greenhouse-2026-11-11.jsonl").read_text().splitlines()]
    assert recs == [{"employer": "Acme Labs", "job_id": "1000001", "role": "Software Engineer",
                     "site": "greenhouse", "status": "SUBMITTED", "ts": "2026-11-11",
                     "verified_by": "confirmation_url"}]
    # BLOCKED with no verifier writes no outcome
    assert not (data / "profiles" / "p" / "logs" / "apply" / "greenhouse-2026-11-12.jsonl").exists()


def test_batch_is_all_or_nothing_on_one_bad_row(tmp_path, capsys):
    data = make_data(tmp_path)
    rows = tmp_path / "rows.csv"
    bad = "2026-11-12,greenhouse,Beta Works,Tech Lead,1000002,SUBMITTED,,2026-11-12"  # SUBMITTED, no verifier
    write_rows(rows, ROW_A, bad)
    assert batch(data, rows) == 2
    assert "error: row 2:" in capsys.readouterr().err
    assert not (data / "profiles" / "p" / "apply" / "log.csv").exists()
    assert not (data / "profiles" / "p" / "logs").exists()


def test_batch_second_run_changes_nothing(tmp_path, capsys):
    ensure_profile(tmp_path)
    data = make_data(tmp_path)
    rows = tmp_path / "rows.csv"
    write_rows(rows, ROW_A, ROW_B)
    assert batch(data, rows) == 0
    log_before = (data / "profiles" / "p" / "apply" / "log.csv").read_bytes()
    jsonl = data / "profiles" / "p" / "logs" / "apply" / "greenhouse-2026-11-11.jsonl"
    jsonl_before = jsonl.read_bytes()
    capsys.readouterr()
    assert batch(data, rows) == 0
    out = capsys.readouterr().out
    assert "0 new, 0 updated, 2 unchanged" in out
    assert "outcomes: 0 written" in out
    assert (data / "profiles" / "p" / "apply" / "log.csv").read_bytes() == log_before
    assert jsonl.read_bytes() == jsonl_before


def test_batch_updates_an_existing_row_in_place(tmp_path, capsys):
    ensure_profile(tmp_path)
    data = make_data(tmp_path)
    rows = tmp_path / "rows.csv"
    write_rows(rows, ROW_B)
    batch(data, rows)
    write_rows(rows, ROW_B.replace("BLOCKED,,", "UNCONFIRMED,gmail,"))
    capsys.readouterr()
    assert batch(data, rows) == 0
    assert "0 new, 1 updated, 0 unchanged" in capsys.readouterr().out


@pytest.mark.parametrize("row, reason", [
    ("2026-11-12,greenhouse,Beta Works,Tech Lead,1000002,ALREADY_APPLIED,confirmation_url,2026-11-12",
     "must be verified by site_applied_list or human"),
    ("2026-11-12,greenhouse,Beta Works,Tech Lead,1000002,ALREADY_APPLIED,,2026-11-12",
     "must be verified by site_applied_list or human"),
    ("2026-11-12,greenhouse,Beta Works,Tech Lead,1000002,DONE,,2026-11-12", "unknown status"),
])
def test_batch_rejects_already_applied_without_a_site_or_human_verifier(tmp_path, capsys, row, reason):
    data = make_data(tmp_path)
    rows = tmp_path / "rows.csv"
    write_rows(rows, ROW_A, row)
    assert batch(data, rows) == 2
    err = capsys.readouterr().err
    assert "error: row 2:" in err and reason in err
    assert not (data / "profiles" / "p" / "apply" / "log.csv").exists()


def test_batch_refuses_a_duplicate_site_and_job_id_inside_the_file(tmp_path, capsys):
    data = make_data(tmp_path)
    rows = tmp_path / "rows.csv"
    write_rows(rows, ROW_A, ROW_A)
    assert batch(data, rows) == 2
    assert "error: row 2:" in capsys.readouterr().err


def test_batch_refuses_an_id_number_in_a_field(tmp_path, capsys):
    ensure_profile(tmp_path)
    data = make_data(tmp_path)
    rows = tmp_path / "rows.csv"
    write_rows(rows, ROW_A.replace("Software Engineer", f"documento {FAKE_DOC_DIGITS}"))
    assert batch(data, rows) == 2
    err = capsys.readouterr().err
    assert "government ID number" in err
    assert FAKE_DOC_DIGITS not in err
    assert not (data / "profiles" / "p" / "apply" / "log.csv").exists()


def test_check_rejects_a_formatted_cpf_without_echoing_it(tmp_path, capsys):
    log = tmp_path / "log.csv"
    log.write_text(f"{HEADER}\n2026-11-11,example,Acme,Dev {FAKE_CPF},1000001,SKIPPED\n", encoding="utf-8")
    assert run("check", "--log", str(log)) == 2
    err = capsys.readouterr().err
    assert f"{log}:2:" in err
    assert FAKE_CPF not in err and "111" not in err


def test_check_rejects_a_documento_label_and_its_jsonl_twin(tmp_path, capsys):
    ensure_profile(tmp_path)
    log = tmp_path / "log.csv"
    log.write_text(f"{HEADER}\n2026-11-11,example,Acme,documento {FAKE_DOC_DIGITS},1000001,SKIPPED\n",
                   encoding="utf-8")
    assert run("check", "--log", str(log)) == 2
    assert FAKE_DOC_DIGITS not in capsys.readouterr().err

    data = tmp_path / "data"
    ensure_profile(data)
    (data / "profiles" / "p" / "logs" / "apply").mkdir(parents=True)
    jl = data / "profiles" / "p" / "logs" / "apply" / "example-2026-11-11.jsonl"
    jl.write_text(json.dumps({"job_id": "1", "role": f"passport {FAKE_DOC_DIGITS}", "site": "example",
                              "status": "SKIPPED", "ts": "2026-11-11", "verified_by": "",
                              "employer": "Acme"}) + "\n", encoding="utf-8")
    assert run("check", "--log", str(log), "--data", str(data)) == 2
    err = capsys.readouterr().err
    assert str(jl) in err and FAKE_DOC_DIGITS not in err


def test_check_warns_on_a_submitted_row_without_an_outcome_and_strict_fails(tmp_path, capsys):
    ensure_profile(tmp_path)
    data = make_data(tmp_path)
    (data / "profiles" / "p" / "apply").mkdir()
    log = data / "profiles" / "p" / "apply" / "log.csv"
    log.write_text(f"{HEADER}\n2026-11-11,greenhouse,Acme Labs,Dev,1000001,SUBMITTED\n", encoding="utf-8")
    capsys.readouterr()
    assert run("check", "--log", str(log), "--data", str(data)) == 0
    assert "warning: no outcome for greenhouse 1000001" in capsys.readouterr().out
    assert run("check", "--log", str(log), "--data", str(data), "--strict") == 2
    # once the outcome exists, the warning goes away
    assert run("outcome", "--data", str(data), "--site", "greenhouse", "--job-id", "1000001",
               "--employer", "Acme Labs", "--role", "Dev", "--status", "SUBMITTED",
               "--ts", "2026-11-11", "--verified-by", "confirmation_url") == 0
    capsys.readouterr()
    assert run("check", "--log", str(log), "--data", str(data), "--strict") == 0
    assert "warning" not in capsys.readouterr().out


def test_batch_keeps_comments_and_unrelated_lines_byte_identical(tmp_path, capsys):
    ensure_profile(tmp_path)
    data = make_data(tmp_path)
    (data / "profiles" / "p" / "apply").mkdir()
    log = data / "profiles" / "p" / "apply" / "log.csv"
    original = (f"# TODO-RUI: batch 1 rows are elsewhere\n{HEADER}\n# another note\n"
                "2026-11-01,example,Acme,Dev,1,SKIPPED\n"
                "2026-11-02,greenhouse,Acme Labs,Dev,1000001,CANDIDATE\n"
                "# trailing note\n")
    log.write_bytes(original.encode())
    rows = tmp_path / "rows.csv"
    write_rows(rows, ROW_A)  # updates the CANDIDATE line in place
    assert batch(data, rows) == 0
    text = log.read_text(encoding="utf-8")
    assert text.splitlines() == [
        "# TODO-RUI: batch 1 rows are elsewhere",
        HEADER,
        "# another note",
        "2026-11-01,example,Acme,Dev,1,SKIPPED",
        "2026-11-11,greenhouse,Acme Labs,Software Engineer,1000001,SUBMITTED",
        "# trailing note",
    ]


# ---- legacy allowlist: apply/legacy-outcomes.csv (ADR-054). Fake data only. ----

SUB_1 = "2026-11-11,greenhouse,Acme Labs,Dev,1000001,SUBMITTED"
SUB_2 = "2026-11-11,greenhouse,Acme Labs,Dev,1000002,SUBMITTED"
LEGACY_HEADER = "site,job_id,reason"


def legacy_setup(tmp_path, log_rows, allow=None, outcome_for=()):
    data = tmp_path / "data"
    (data / "profiles" / "p" / "apply").mkdir(parents=True)
    ensure_profile(data)
    log = data / "profiles" / "p" / "apply" / "log.csv"
    log.write_text(HEADER + "\n" + "".join(r + "\n" for r in log_rows), encoding="utf-8")
    if allow is not None:
        (data / "profiles" / "p" / "apply" / "legacy-outcomes.csv").write_text(
            LEGACY_HEADER + "\n" + "".join(a + "\n" for a in allow), encoding="utf-8")
    for job_id in outcome_for:
        (data / "profiles" / "p" / "logs" / "apply").mkdir(parents=True, exist_ok=True)
        with (data / "profiles" / "p" / "logs" / "apply" / "greenhouse-2026-11-11.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"employer": "Acme Labs", "job_id": job_id, "role": "Dev",
                                 "site": "greenhouse", "status": "SUBMITTED", "ts": "2026-11-11",
                                 "verified_by": "confirmation_url"}) + "\n")
    return data, log


def strict(data, log):
    return run("check", "--log", str(log), "--data", str(data), "--strict")


def test_legacy_row_passes_strict_and_is_counted(tmp_path, capsys):
    ensure_profile(tmp_path)
    data, log = legacy_setup(tmp_path, [SUB_1], allow=["greenhouse,1000001,legacy: test"])
    capsys.readouterr()
    assert strict(data, log) == 0
    out = capsys.readouterr().out
    assert "legacy: 1" in out and "warning" not in out


def test_unlisted_missing_outcome_still_fails_strict(tmp_path, capsys):
    ensure_profile(tmp_path)
    data, log = legacy_setup(tmp_path, [SUB_1, SUB_2], allow=["greenhouse,1000001,legacy: test"])
    capsys.readouterr()
    assert strict(data, log) == 2
    captured = capsys.readouterr()
    assert "warning: no outcome for greenhouse 1000002" in captured.out
    assert "legacy: 1" in captured.out
    assert "--strict: 1 SUBMITTED row(s) without an outcome" in captured.err


def test_listed_row_that_now_has_an_outcome_warns_and_exits_0(tmp_path, capsys):
    ensure_profile(tmp_path)
    data, log = legacy_setup(tmp_path, [SUB_1], allow=["greenhouse,1000001,legacy: test"],
                             outcome_for=["1000001"])
    capsys.readouterr()
    assert strict(data, log) == 0
    out = capsys.readouterr().out
    assert "warning: legacy entry has an outcome: greenhouse 1000001" in out
    assert "legacy: 0" in out


def test_listed_key_without_a_row_warns_and_does_not_echo_the_id(tmp_path, capsys):
    ensure_profile(tmp_path)
    data, log = legacy_setup(tmp_path, [SUB_1], allow=["greenhouse,1000001,legacy: test",
                                                       "greenhouse,9000009,legacy: stale"])
    capsys.readouterr()
    assert strict(data, log) == 0
    out = capsys.readouterr().out
    assert "warning: legacy entry at line 3 has no SUBMITTED row in the log" in out
    assert "9000009" not in out


def test_missing_allowlist_file_behaves_as_before(tmp_path, capsys):
    ensure_profile(tmp_path)
    data, log = legacy_setup(tmp_path, [SUB_1])  # no legacy file
    capsys.readouterr()
    assert strict(data, log) == 2
    out = capsys.readouterr().out
    assert "warning: no outcome for greenhouse 1000001" in out and "legacy: 0" in out
    assert run("check", "--log", str(log)) == 0  # without --data nothing is checked for outcomes


@pytest.mark.parametrize("content", [
    "",                                              # empty file
    "site,job,reason\ngreenhouse,1000001,x\n",       # wrong header
    "site,job_id,reason\ngreenhouse,1000001\n",      # too few fields
    "site,job_id,reason\ngreenhouse,1000001,\n",     # blank reason
    "site,job_id,reason\ngreenhouse,1000001,a\ngreenhouse,1000001,b\n",  # duplicate
])
def test_allowlist_header_and_entries_are_validated(tmp_path, capsys, content):
    data, log = legacy_setup(tmp_path, [SUB_1])
    (data / "profiles" / "p" / "apply" / "legacy-outcomes.csv").write_text(content, encoding="utf-8")
    assert strict(data, log) == 2
    assert "error:" in capsys.readouterr().err


def test_allowlist_reason_with_an_id_number_is_refused_without_echo(tmp_path, capsys):
    ensure_profile(tmp_path)
    fake = "-".join([".".join(["111", "222", "333"]), "44"])
    data, log = legacy_setup(tmp_path, [SUB_1], allow=[f"greenhouse,1000001,legacy {fake}"])
    capsys.readouterr()
    assert strict(data, log) == 2
    err = capsys.readouterr().err
    assert "government ID number" in err and fake not in err


def test_legacy_count_is_per_row_when_a_key_repeats(tmp_path, capsys):
    ensure_profile(tmp_path)
    # several log rows can share a site and job ID (the Glassdoor rows with no job ID); each row counts
    data, log = legacy_setup(tmp_path, [SUB_1, SUB_1.replace("Dev", "Other role")],
                             allow=["greenhouse,1000001,legacy: test"])
    capsys.readouterr()
    assert strict(data, log) == 0
    assert "legacy: 2" in capsys.readouterr().out


# ---- cross-site duplicate check: seen / normalise_role (ADR-056(a)) ---------------------------

def _row(log, **kw):
    base = {"site": "linkedin", "employer": "Example", "role": "Senior Engineer", "job_id": "1",
            "status": "SUBMITTED", "when": "2026-11-11"}
    base.update(kw)
    return applylog.append(log, **base)


@pytest.mark.parametrize("raw, key", [
    ("Senior Software Engineer (Java) - remote (m/f/n)", "senior software engineer java"),
    ("Senior Software Engineer (Java)", "senior software engineer java"),
    ("Engineer (m/w/d) (Remote)", "engineer"),
    ("Engineer - Remote (f/m/x)", "engineer"),
    ("Lead Engineer (all genders)", "lead engineer"),
    ("Engineer, Java / Linux", "engineer java linux"),
    ("  Engineer   Platform  ", "engineer platform"),
])
def test_normalise_role_strips_markers_and_punctuation(raw, key):
    assert applylog.normalise_role(raw) == key


def test_seen_matches_same_role_across_sites_despite_gender_and_remote_tags(log):
    _row(log, site="linkedin", role="Senior Software Engineer (Java) - remote (m/f/n)")
    matches = applylog.seen(log, "Example", "Senior Software Engineer (Java)")
    assert [(r["site"], r["status"]) for r in matches] == [("linkedin", "SUBMITTED")]


def test_seen_matches_one_aggregator_role_reposted_under_new_job_ids(log):
    _row(log, site="linkedin", employer="Fakeco Staffing", role="Java Fullstack Engineer", job_id="111")
    _row(log, site="linkedin", employer="Fakeco Staffing", role="Java Fullstack Engineer", job_id="222")
    assert len(applylog.seen(log, "Fakeco Staffing", "Java Fullstack Engineer")) == 2


def test_seen_ignores_a_different_role_at_the_same_employer(log):
    _row(log, role="Senior Engineer")
    assert applylog.seen(log, "Example", "Staff Engineer") == []


def test_seen_ignores_skipped_rows(log):
    _row(log, role="Senior Engineer", status="SKIPPED")
    assert applylog.seen(log, "Example", "Senior Engineer") == []


def test_seen_matches_employer_through_canon_spacing_and_case(log):
    _row(log, employer="Acme-Labs", role="Senior Engineer")
    assert len(applylog.seen(log, "ACME  labs", "Senior Engineer (m/f/n)")) == 1


def test_seen_on_missing_log_is_empty(tmp_path):
    assert applylog.seen(tmp_path / "none.csv", "Example", "Senior Engineer") == []


def test_seen_cli_prints_matches_and_exits_1(log, capsys):
    _row(log, site="smartrecruiters", job_id="abc", role="Senior Engineer (m/f/n) - Remote")
    code = applylog.main(["seen", "--log", str(log), "--employer", "Example",
                          "--role", "Senior Engineer (m/f/n) - Remote"])
    out = capsys.readouterr().out
    assert code == 1
    assert out == "smartrecruiters,abc,2026-11-11,SUBMITTED\n"


def test_seen_cli_no_match_exits_0_and_prints_nothing(log, capsys):
    _row(log, role="Senior Engineer")
    code = applylog.main(["seen", "--log", str(log), "--employer", "Example", "--role", "Staff Engineer"])
    assert code == 0
    assert capsys.readouterr().out == ""


def test_check_flags_cr_and_conflict_markers(tmp_path):
    log = tmp_path / "profiles" / "p" / "apply" / "log.csv"
    log.parent.mkdir(parents=True)
    log.write_bytes(b"date,site,employer,role,job_id,status\r\n2026-11-19,greenhouse,A,R,1,SUBMITTED\r\n")
    errors, *_ = applylog.check_log(log)
    assert any("CR" in e for e in errors)
    log.write_text("date,site,employer,role,job_id,status\n<<<<<<< HEAD\n"
                   "2026-11-19,greenhouse,A,R,1,SUBMITTED\n", encoding="utf-8")
    try:
        errors, *_ = applylog.check_log(log)
    except applylog.ApplyLogError:
        return  # an unreadable row also fails the check, which is acceptable
    assert any("conflict marker" in e for e in errors)


def test_check_warns_on_outcome_without_log_row(tmp_path):
    ensure_profile(tmp_path)
    log = tmp_path / "profiles" / "p" / "apply" / "log.csv"
    add(log, job_id="1", status="SUBMITTED")
    data = tmp_path
    out = data / "profiles" / "p" / "logs" / "apply"
    out.mkdir(parents=True)
    (out / "greenhouse-2026-11-19.jsonl").write_text(
        '{"site": "glassdoor", "job_id": "1"}\n{"site": "glassdoor", "job_id": "99"}\n', encoding="utf-8")
    errors, gaps, warnings, rows, legacy = applylog.check_log(log, data)
    assert not errors and not gaps
    assert warnings == ["outcome without a log row: glassdoor 99"]


# ---- reconcile: Applied-list entries the log does not cover (ADR-062) --------------------------

def test_unlogged_lists_entries_with_no_applied_row(log):
    _row(log, employer="Example", role="Senior Engineer")
    _row(log, employer="Skipped Co", role="Dev", status="SKIPPED")
    entries = [{"employer": "Example", "role": "Senior Engineer (m/f/n)"},
               {"employer": "KLx", "role": "Tech Lead"},
               {"employer": "Skipped Co", "role": "Dev"}]
    assert [e["employer"] for e in applylog.unlogged(log, entries)] == ["KLx", "Skipped Co"]


def test_unlogged_matches_across_sites(log):
    _row(log, site="smartrecruiters", employer="InPost", role="Senior Engineer")
    assert applylog.unlogged(log, [{"employer": "InPost", "role": "Senior Engineer"}]) == []


def test_unlogged_matches_a_hidden_employer_entry_on_the_role(log):
    _row(log, site="arc", employer="arc-hidden-q3glsx4e84", role="Senior AI Engineer (RAG, Backend)")
    _row(log, site="arc", employer="arc-hidden-pwznkmqr53", role="Senior Data Engineer")
    entries = [{"employer": "arc-hidden", "role": "Senior AI Engineer (RAG, Backend)"},
               {"employer": "", "role": "Senior Data Engineer - Fulltime - Worldwide"},
               {"employer": "hidden", "role": "Full-Stack Voice AI Engineer"}]
    assert [e["role"] for e in applylog.unlogged(log, entries)] == ["Full-Stack Voice AI Engineer"]


def test_a_hidden_employer_entry_is_not_covered_by_a_named_employer_row_or_a_skipped_row(log):
    _row(log, site="greenhouse", employer="Example", role="Senior Engineer")
    _row(log, site="arc", employer="arc-hidden-x1", role="Senior Engineer", status="SKIPPED")
    assert len(applylog.unlogged(log, [{"employer": "", "role": "Senior Engineer"}])) == 1


def test_a_hidden_employer_entry_needs_a_whole_word_prefix(log):
    _row(log, site="arc", employer="arc-hidden-x1", role="Senior Engineer")
    assert len(applylog.unlogged(log, [{"employer": "", "role": "Senior Engineering Manager"}])) == 1


def test_reconcile_cli_prints_gaps_and_exits_1(log, tmp_path, capsys):
    _row(log, employer="Example", role="Senior Engineer")
    f = tmp_path / "applied.csv"
    f.write_text('employer,role,date\nExample,Senior Engineer,2026-11-19\n"Epam Systems","Senior Software Engineer (Full stack, Kafka)",2026-11-20\n',
                 encoding="utf-8")
    assert applylog.main(["reconcile", "--log", str(log), "--file", str(f)]) == 1
    assert capsys.readouterr().out.strip() == 'Epam Systems,"Senior Software Engineer (Full stack, Kafka)"'


def test_reconcile_cli_exits_0_when_everything_is_logged(log, tmp_path):
    _row(log, employer="Example", role="Senior Engineer")
    f = tmp_path / "applied.csv"
    f.write_text("employer,role\nExample,Senior Engineer\n", encoding="utf-8")
    assert applylog.main(["reconcile", "--log", str(log), "--file", str(f)]) == 0


def test_reconcile_cli_rejects_a_file_without_the_header(log, tmp_path, capsys):
    f = tmp_path / "applied.csv"
    f.write_text("company,title\nExample,Dev\n", encoding="utf-8")
    assert applylog.main(["reconcile", "--log", str(log), "--file", str(f)]) == 2
    assert "employer,role" in capsys.readouterr().err


def test_a_failure_line_in_the_outcomes_folder_is_not_an_orphan_outcome(tmp_path, capsys):
    """faillog writes its lines beside the outcome lines (issue #118); the check must not count them."""
    (tmp_path / "profiles/p/apply").mkdir(parents=True)
    (tmp_path / "profiles/p/profile.yaml").write_text("id: p\n")
    (tmp_path / "profiles/p/apply/log.csv").write_text("date,site,employer,role,job_id,status\n")
    folder = tmp_path / "profiles/p/logs/apply"
    folder.mkdir(parents=True)
    (folder / "2026-01-02.jsonl").write_text(
        '{"at": "2026-01-02T00:00:00+00:00", "candidate_key": "k", "error_code": "X", "url": "https://x.test/1"}\n')
    keys, problems = applylog._outcome_keys(tmp_path, "p")
    assert keys == set() and problems == []


def test_unlogged_matches_an_employer_name_that_is_a_whole_word_prefix(log):
    _row(log, employer="OLX Group", role="Software Engineer (SRE focus)")
    _row(log, employer="Viseven Group", role="Transformation Program Manager")
    entries = [{"employer": "OLX", "role": "Software Engineer (SRE focus)"},
               {"employer": "Viseven", "role": "Transformation Program Manager"}]
    assert applylog.unlogged(log, entries) == []


# ---- reconcile: hidden-employer rows cover one entry each, tag-only extensions (ADR-118, issue #200) ----

def _hidden_rows(log, *roles):
    for n, role in enumerate(roles, 1):
        _row(log, site="arc", employer=f"arc-hidden-x{n}", role=role, job_id=f"x{n}")


def _gaps(log, *roles):
    return [e["role"] for e in applylog.unlogged(log, [{"employer": "", "role": r} for r in roles])]


def test_one_hidden_row_does_not_cover_a_longer_title_of_another_job(log):
    _hidden_rows(log, "Senior Developer")
    assert _gaps(log, "Senior Developer", "Senior Developer (Data Pipelines) - WW - FT") == [
        "Senior Developer (Data Pipelines) - WW - FT"]


def test_a_hidden_entry_with_only_tag_words_added_is_covered(log):
    _hidden_rows(log, "Senior Developer")
    assert _gaps(log, "Senior Developer - Fulltime - Worldwide") == []


def test_a_hidden_entry_with_role_words_in_a_parenthesis_is_a_gap(log):
    _hidden_rows(log, "Senior Developer")
    assert _gaps(log, "Senior Developer (Data Pipelines) - WW - FT") == ["Senior Developer (Data Pipelines) - WW - FT"]


def test_a_hidden_entry_is_covered_by_a_row_with_the_longer_title(log):
    _hidden_rows(log, "Senior Developer - Fulltime")
    assert _gaps(log, "Senior Developer") == []


def test_one_hidden_row_covers_one_of_two_identical_entries(log):
    _hidden_rows(log, "Senior Developer")
    assert _gaps(log, "Senior Developer", "Senior Developer") == ["Senior Developer"]


def test_exact_pairs_are_made_before_tag_pairs(log):
    _hidden_rows(log, "Senior Developer", "Senior Developer - Remote - EMEA")
    assert _gaps(log, "Senior Developer - Remote - EMEA", "Senior Developer") == []


def test_an_exact_entry_takes_the_row_before_a_tag_entry_listed_first(log):
    _hidden_rows(log, "Senior Developer")
    assert _gaps(log, "Senior Developer - Fulltime", "Senior Developer") == ["Senior Developer - Fulltime"]


def test_a_hidden_entry_with_a_trailing_role_word_is_a_gap(log):
    _hidden_rows(log, "Senior Developer")
    assert _gaps(log, "Senior Developer Lead") == ["Senior Developer Lead"]


def test_a_skipped_hidden_row_or_a_named_row_does_not_cover_a_hidden_entry(log):
    _row(log, site="arc", employer="arc-hidden-x1", role="Senior Developer", status="SKIPPED")
    _row(log, site="greenhouse", employer="Example", role="Senior Developer", job_id="2")
    assert _gaps(log, "Senior Developer", "Senior Developer - Fulltime") == [
        "Senior Developer", "Senior Developer - Fulltime"]


@pytest.mark.parametrize("role", ["", "   ", "- / -", "(m/f/n)"])
def test_a_hidden_entry_with_an_empty_title_is_a_gap(log, role):
    _hidden_rows(log, "Senior Developer")
    assert _gaps(log, role) == [role]


def test_an_empty_hidden_row_title_covers_nothing(log):
    _hidden_rows(log, "", "Senior Developer")
    assert _gaps(log, "Fulltime", "Remote") == ["Fulltime", "Remote"]


@pytest.mark.parametrize("word", sorted(applylog.HIDDEN_TAG_WORDS))
def test_each_tag_word_alone_extends_a_covered_title(log, word):
    _hidden_rows(log, "Senior Developer")
    assert _gaps(log, f"Senior Developer - {word.upper()}") == []


def test_an_unknown_extra_word_makes_a_gap(log):
    _hidden_rows(log, "Senior Developer")
    assert _gaps(log, "Senior Developer - Fulltime - Pipelines") == ["Senior Developer - Fulltime - Pipelines"]


def test_unlogged_keeps_input_order_with_hidden_and_named_entries_mixed(log):
    _row(log, employer="Example", role="Senior Engineer")
    _hidden_rows(log, "Senior Developer")
    entries = [{"employer": "", "role": "Senior Developer - Fulltime"},
               {"employer": "Other Co", "role": "Tech Lead"},
               {"employer": "Example", "role": "Senior Engineer"},
               {"employer": "hidden", "role": "Senior Developer (Data Pipelines)"},
               {"employer": "arc-hidden", "role": "Staff Developer"}]
    assert applylog.unlogged(log, entries) == [entries[1], entries[3], entries[4]]


def test_unlogged_prefix_match_needs_the_same_role_a_whole_word_and_an_applied_row(log):
    _row(log, employer="OLX Group", role="Software Engineer (SRE focus)")
    _row(log, employer="Apple Bank", role="Teller", status="SKIPPED")
    entries = [{"employer": "OLX", "role": "Staff Engineer"},
               {"employer": "OL", "role": "Software Engineer (SRE focus)"},
               {"employer": "Apple", "role": "Teller"}]
    assert len(applylog.unlogged(log, entries)) == 3


def test_seen_stays_exact_so_the_duplicate_check_is_not_loosened(log):
    _row(log, employer="OLX Group", role="Software Engineer (SRE focus)")
    assert applylog.seen(log, "OLX", "Software Engineer (SRE focus)") == []


def test_reconcile_ignores_a_trailing_requisition_number(log):
    """9 Dec Braintrust: the site lists "... REMOTE US ONLY - 1129", the log row has no number (ADR-098)."""
    _row(log, site="braintrust", employer="Etsy", role="Software Engineer (Scala + ML Systems) REMOTE US ONLY")
    entry = {"employer": "Etsy", "role": "Software Engineer (Scala + ML Systems) REMOTE US ONLY - 1129"}
    assert applylog.unlogged(log, [entry]) == []
    assert applylog.seen(log, entry["employer"], entry["role"]) == []  # the duplicate check stays exact


def test_reconcile_requisition_strip_does_not_merge_different_roles(log):
    _row(log, site="braintrust", employer="Etsy", role="Software Engineer")
    assert len(applylog.unlogged(log, [{"employer": "Etsy", "role": "Software Engineering Manager - 1129"}])) == 1
    assert len(applylog.unlogged(log, [{"employer": "Etsy", "role": "Software Engineer 2"}])) == 1


def test_check_rejects_an_arc_hidden_row_without_its_job_id(tmp_path, capsys):
    # ADR-115: reconcile matches hidden-employer Arc rows only as arc-hidden-<job_id>.
    ensure_profile(tmp_path)
    data = make_data(tmp_path)
    (data / "profiles" / "p" / "apply").mkdir()
    log = data / "profiles" / "p" / "apply" / "log.csv"
    log.write_text(f"{HEADER}\n2026-12-23,arc,arc-hidden,AI Developer,q7u912krzw,SUBMITTED\n", encoding="utf-8")
    capsys.readouterr()
    assert run("check", "--log", str(log), "--data", str(data)) == 2
    assert "must be arc-hidden-<job_id> (ADR-115)" in capsys.readouterr().err
    log.write_text(f"{HEADER}\n2026-12-23,arc,arc-hidden-q7u912krzw,AI Developer,q7u912krzw,SKIPPED\n", encoding="utf-8")
    assert run("check", "--log", str(log), "--data", str(data)) == 0


def test_a_thai_employer_name_matches_itself(log):
    _row(log, site="jobsdb", employer="บริษัท พีพีพี คลับ จำกัด", role="Court Assistant Manager")
    assert applylog.seen(log, "บริษัท พีพีพี คลับ จำกัด", "Court Assistant Manager")
    assert applylog.unlogged(log, [{"employer": "บริษัท พีพีพี คลับ จำกัด", "role": "Court Assistant Manager"}]) == []
    assert not applylog.seen(log, "บริษัท อื่น จำกัด", "Court Assistant Manager")


def test_a_jobsdb_private_advertiser_is_covered_by_a_hidden_row(log):
    _row(log, site="jobsdb", employer="jobsdb-hidden-96676713", role="Java Developer")
    for shown in ("Private Advertiser", "ผู้ประกอบการไม่เปิดเผยชื่อบริษัท"):
        assert applylog.unlogged(log, [{"employer": shown, "role": "Java Developer"}]) == []


def test_reconcile_ignores_compound_spelling_and_board_tails(log):
    _row(log, site="jobsdb", employer="Acme", role="Senior Frontend Engineer")
    _row(log, site="jobsdb", employer="Persol", role="Data Engineer (AI)", job_id="2")
    entries = [{"employer": "Acme", "role": "Senior Front-end Engineer"},
               {"employer": "Persol", "role": "Data Engineer (AI) – BTS Phloen Chit (ID: 719095)"}]
    assert applylog.unlogged(log, entries) == []
    assert len(applylog.unlogged(log, [{"employer": "Persol", "role": "Data Engineer (AI) - Payments"}])) == 1
