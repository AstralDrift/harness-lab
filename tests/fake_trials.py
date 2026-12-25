"""One made-up Harbor trial on disk. No imports but json: the stand-ins for Harbor load this once per trial."""
import json


def call(t0, status=200, prompt=1000, cached=400, out=30):
    return dict(t0=t0, status=status, model_s=1.5, prompt_tokens=prompt, cached_tokens=cached, completion_tokens=out,
                cut=False, sent={"reasoning_effort": "xhigh"})


def trial(jobs, job, task, kind="pass", start=10, calls=None):
    """kind: pass, fail, timeout, late-pass, noverdict, timeout-noverdict, no-trajectory (a pass), 500 (a pass whose first call failed) or 500-last (its last call failed). The agent runs from start to start+10, the trial to +20."""
    d = jobs / job / f"{task}__x{start}"
    (d / "verifier").mkdir(parents=True)
    at = "1970-01-01T00:00:{:02}Z".format
    exc = {"timeout": "AgentTimeoutError", "late-pass": "AgentTimeoutError", "noverdict": "RuntimeError", "timeout-noverdict": "AgentTimeoutError"}.get(kind)
    good = kind in ("pass", "late-pass", "500", "500-last", "no-trajectory")
    (d / "config.json").write_text(json.dumps({"task": {"path": "/t/" + task}}))
    (d / "result.json").write_text(json.dumps(dict(
        task_name="terminal-bench/" + task, finished_at=at(start + 20), agent_info={"version": "1"},
        agent_execution={"started_at": at(start), "finished_at": at(start + 10)},
        exception_info=exc and {"exception_type": exc},
        verifier_result=None if kind.endswith("noverdict") else {"rewards": {"reward": float(good)}})))
    (d / "verifier/ctrf.json").write_text(json.dumps({"results": {"tests": [
        dict(name="test_outputs.py::test_a", status="passed"),
        dict(name="test_outputs.py::test_b", status="passed" if good else "failed")]}}))
    if kind != "no-trajectory":
        (d / "agent").mkdir()
        (d / "agent/trajectory.json").write_text('{"agent": {"name": "made up"}, "steps": []}')
    (jobs / "proxy").mkdir(exist_ok=True)
    calls = calls or [call(start + 1, 500 if kind == "500" else 200), call(start + 2, 500 if kind == "500-last" else 200, 2000, 1000, 60)]
    with open(jobs / "proxy" / (job + ".jsonl"), "a") as f:
        f.writelines(json.dumps(c) + "\n" for c in calls)
