"""The trial register: declared once, run once, and harder to pass as trials accumulate."""
from __future__ import annotations

import json

import pytest

from paper_fund import trials

SPEC = {"rule": "rising", "threshold": 0.5, "start": "2027-01-01"}
WHY = "Rising shorts should precede a weaker month."


def test_declare_then_record_once(tmp_path):
    register = trials.Register(tmp_path / "trials.jsonl")
    first = register.declare("rising-a", SPEC, WHY)
    assert first["sealed"] == trials.fingerprint(SPEC) and register.count() == 1
    assert register.declared("rising-a")["why"] == WHY
    done = register.record("rising-a", SPEC, {"verdict": "falsified"})
    assert done["prev"] == first["hash"] and [e["kind"] for e in register.entries()] == ["declared", "result"]
    with pytest.raises(trials.TrialError, match="already has its result"):
        register.record("rising-a", SPEC, {"verdict": "signal"})


def test_a_result_needs_the_declared_specification(tmp_path):
    register = trials.Register(tmp_path / "trials.jsonl")
    register.declare("rising-a", SPEC, WHY)
    with pytest.raises(trials.TrialError, match="changed since it was declared"):
        register.record("rising-a", {**SPEC, "threshold": 0.4}, {"verdict": "signal"})
    with pytest.raises(trials.TrialError, match="never declared"):
        register.record("other", SPEC, {"verdict": "signal"})
    with pytest.raises(trials.TrialError, match="never declared"):
        register.declared("other")
    assert len(register.entries()) == 1


def test_names_reasons_and_duplicates_are_checked(tmp_path):
    register = trials.Register(tmp_path / "trials.jsonl")
    for name, why in (("Bad Name", WHY), ("x", WHY), ("fine-name", "short"), ("fine-name", "w" * 501)):
        with pytest.raises(trials.TrialError, match="needs a short lowercase name"):
            register.declare(name, SPEC, why)
    register.declare("rising-a", SPEC, WHY)
    with pytest.raises(trials.TrialError, match="already declared"):
        register.declare("rising-a", {**SPEC, "threshold": 1.0}, WHY)
    with pytest.raises(trials.TrialError, match="under another name"):
        register.declare("rising-b", SPEC, WHY)
    assert register.count() == 1


def test_an_edited_register_is_refused(tmp_path):
    path = tmp_path / "trials.jsonl"
    register = trials.Register(path)
    register.declare("rising-a", SPEC, WHY)
    register.declare("rising-b", {**SPEC, "threshold": 1.0}, WHY)
    lines = path.read_text().splitlines()
    edited = json.loads(lines[0])
    edited["spec"]["threshold"] = 0.1
    path.write_text("\n".join([json.dumps(edited, sort_keys=True), lines[1]]) + "\n")
    with pytest.raises(trials.TrialError, match="line 1: chain broken"):
        register.entries()
    path.write_text(lines[1] + "\n")                                   # the first line removed
    with pytest.raises(trials.TrialError, match="line 1: chain broken"):
        register.count()
    path.write_text("not json\n")
    with pytest.raises(trials.TrialError, match="not JSON"):
        register.declare("rising-c", SPEC, WHY)


def test_the_bar_rises_with_the_number_of_trials():
    assert trials.bar(0) == trials.bar(1) == trials.bar(2) == 2.0       # never under two standard errors
    assert trials.bar(5) == 2.326 and trials.bar(20) == 2.807
    assert trials.bar(100) > trials.bar(20)
