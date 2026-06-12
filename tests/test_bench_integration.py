"""Integration: the benchmark orchestrator end-to-end on local toy tasks,
driven by scripted adapters - the whole rig at zero token cost."""

import json

import evals.run as evals_run
from tests.helpers import ScriptedAdapter, call, done_call, turn

SCRIPTS = {
    "hello-artifact": [
        turn("create", call("bash", command="printf 'hello from kavel\\n' > out.txt")),
        turn("done", done_call("created", "cat out.txt", "hello from kavel")),
    ],
    "fix-failing-test": [
        turn("look", call("read_file", path="calc.py")),
        turn("fix", call("edit_file", path="calc.py", old_str="return a - b  # bug: should be addition",
                         new_str="return a + b")),
        turn("verify", call("bash", command="python3 -m unittest test_calc")),
        turn("done", done_call("fixed add()", "python3 -m unittest test_calc", "OK")),
    ],
    "grep-the-needle": [
        turn("search", call("bash", command="grep -rh 'NEEDLE:' data/ | sed 's/NEEDLE: //' > found.txt; cat found.txt")),
        turn("done", done_call("found it", "cat found.txt", "ZX-4471")),
    ],
    "json-transform": [
        turn("transform", call("bash", command=(
            "python3 -c \"import json; d=[r for r in json.load(open('input.json')) if r['score']>=50];"
            "d.sort(key=lambda r: -r['score']); json.dump(d, open('output.json','w'))\""))),
        turn("done", done_call("wrote output.json", "cat output.json", '"name": "d"')),
    ],
}


def _test_split(tmp_path):
    """The test pins its own split so the frozen production tasks.yaml can
    evolve without breaking CI."""
    p = tmp_path / "tasks.yaml"
    p.write_text(
        "source: local\nseeds: [1]\n"
        "held_in: [hello-artifact, fix-failing-test, grep-the-needle]\n"
        "held_out: [json-transform]\n"
    )
    return p


def test_run_benchmark_local_tasks(tmp_path, monkeypatch):
    def fake_make_adapter(spec, record_path=None):
        return _TaskAwareAdapter()

    monkeypatch.setattr(evals_run, "make_adapter", fake_make_adapter)
    summary = evals_run.run_benchmark(
        model_spec="scripted:fake", split="all", seeds=[1],
        tasks_yaml=_test_split(tmp_path),
        out_dir=tmp_path, run_tag="v0",
        flags={"checker": False},
    )
    assert summary["attempted"] == 4
    assert summary["solved"] == 4
    assert summary["pass_rate"] == 1.0
    assert summary["tps"] > 0
    saved = json.loads((tmp_path / "v0_all_summary.json").read_text())
    assert saved["solved"] == 4


def test_run_benchmark_is_resumable(tmp_path, monkeypatch):
    calls = {"n": 0}

    def fake_make_adapter(spec, record_path=None):
        calls["n"] += 1
        return _TaskAwareAdapter()

    monkeypatch.setattr(evals_run, "make_adapter", fake_make_adapter)
    kw = dict(model_spec="s:f", split="held_out", seeds=[1], out_dir=tmp_path,
              tasks_yaml=_test_split(tmp_path), run_tag="r", flags={"checker": False})
    evals_run.run_benchmark(**kw)
    n_first = calls["n"]
    evals_run.run_benchmark(**kw)  # traces exist: no new adapter built
    assert calls["n"] == n_first


class _TaskAwareAdapter(ScriptedAdapter):
    """Picks the right script by sniffing the task message on first call."""

    def __init__(self):
        super().__init__(turns=[])
        self._initialized = False

    def complete(self, messages, tools):
        if not self._initialized:
            task_msg = messages[1]["content"]
            for task_id, script in SCRIPTS.items():
                marker = {
                    "hello-artifact": "out.txt in the workspace root containing exactly",
                    "fix-failing-test": "Find the bug in calc.py",
                    "grep-the-needle": 'the marker\n"NEEDLE:"',
                    "json-transform": "input.json contains a list of records",
                }[task_id]
                if marker in task_msg:
                    self.turns = [json.loads(json.dumps(t)) for t in script]
                    break
            assert self.turns, f"no script matched task: {task_msg[:200]}"
            self._initialized = True
        return super().complete(messages, tools)
