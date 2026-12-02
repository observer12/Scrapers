import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import lint_workflows as lw  # noqa: E402

SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"


def flows(text):
    return lw.lint("t.yml", text)


GOOD = f"""
name: ok
on: {{ workflow_dispatch: {{ inputs: {{ x: {{ type: string }} }} }} }}
permissions: {{ contents: read }}
jobs:
  j:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@{SHA} # v4.2.2
        with: {{ persist-credentials: false }}
      - env: {{ X: "${{{{ inputs.x }}}}" }}
        run: echo "$X"
"""


def test_a_clean_workflow_has_no_problems():
    assert flows(GOOD) == []


def test_r0_invalid_yaml_is_reported_not_crashed_on():
    bad = "jobs:\n  j:\n    steps:\n      - name: Load the baseline (legacy: token)\n        run: echo\n"
    out = flows(bad)
    assert len(out) == 1 and "R0" in out[0] and "line" in out[0]


def test_r1_requires_top_level_permissions():
    assert any("R1" in p for p in flows(GOOD.replace("permissions: { contents: read }\n", "")))


def test_r2_forbids_pull_request_target():
    bad = GOOD.replace("on: { workflow_dispatch", "on: { pull_request_target: {}, workflow_dispatch")
    assert any("R2" in p for p in flows(bad))


def test_r3_catches_input_and_event_expressions_in_run_but_not_in_env():
    for expr in ("inputs.x", "github.event.pull_request.title", "github.head_ref"):
        bad = GOOD.replace('echo "$X"', f"echo ${{{{ {expr} }}}}")
        assert any("R3" in p for p in flows(bad)), expr
    assert flows(GOOD) == []  # the same value through env: is fine


def test_r4_checkout_must_drop_credentials_unless_the_job_writes_contents():
    no_flag = GOOD.replace("        with: { persist-credentials: false }\n", "")
    assert any("R4" in p for p in flows(no_flag))
    writes = no_flag.replace("    runs-on: ubuntu-latest", "    runs-on: ubuntu-latest\n    permissions: { contents: write }")
    assert flows(writes) == []
    # a job-level permissions block REPLACES the top-level one, so `contents` missing there means no write
    other = no_flag.replace("    runs-on: ubuntu-latest", "    runs-on: ubuntu-latest\n    permissions: { id-token: write }")
    assert any("R4" in p for p in flows(other))


def test_r5_actions_must_be_pinned():
    assert any("R5" in p for p in flows(GOOD.replace(SHA, "v4")))
    assert flows(GOOD.replace("actions/checkout@" + SHA + " # v4.2.2", "./local-action")) == []


def test_every_workflow_in_this_repository_passes():
    problems = []
    for f in sorted(lw.WORKFLOWS.glob("*.y*ml")):
        problems += lw.lint(f.name, f.read_text(encoding="utf-8"))
    assert problems == []
