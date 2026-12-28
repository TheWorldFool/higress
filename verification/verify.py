#!/usr/bin/env python3
"""Verify redacted #5580 / #5603 evidence locally. Requires Python 3.10+. No network."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OLD = "6bfed3cca17398308f2ffda19337a876aa5520af"
FIX = "1d1495e844bc6a922b0cc109795813ed28fc1070"
DEFAULT = "higress-system-higress-gateway"
KEY = "extension_config_discovery.http_filter.extensions.istio.io/wasmplugin/higress-system.cache-control.update_rejected"
WASM = "/opt/plugins/wasm-go/extensions/cache-control/plugin.wasm"
BACKEND = "infra-backend-v1"
D = ROOT / "data"

def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()

def read(file):
    return json.loads(file.read_text(encoding="utf-8"))

def verify_index():
    files = set()
    for row in (ROOT / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        expected, path = row.split("  ", 1)
        file = (ROOT / path).resolve()
        assert file.is_relative_to(ROOT) and path not in files, path
        assert digest(file) == expected, path
        files.add(path)
    present = {x.relative_to(ROOT).as_posix() for x in ROOT.rglob("*")
               if x.is_file() and x.name != "SHA256SUMS" and "__pycache__" not in x.parts}
    assert files == present, files.symmetric_difference(present)
    print(f"PASS  {len(files)} files match SHA256SUMS")

def verify_tests():
    p = read(D / "patch.json")
    assert (p["base"], p["head"]) == (OLD, FIX)
    assert p["git_apply_check"] and p["recreated_exact_git_tree"] and len(p["files"]) == 11
    r = read(D / "six-locations.json")
    assert r["head"] == FIX and r["baseline"] == OLD and r["clean"]
    assert r["candidateCount"] == len(r["rows"]) == 64 and r["baselineCount"] == 20
    for row in r["rows"]:
        item = row["candidate"]
        v = item["actual"]
        assert set(v) == {"pod","workload","service","envoyFilter","podMonitor","controller"}
        assert all(type(x) is str and x == row["expected"] for x in v.values()), row
        assert v["pod"] == v["controller"] and not item["duplicates"]
        if row["case"] == "blue":
            before = row["baseline"]["actual"]
            assert before["pod"] == v["pod"] == v["controller"] == "blue"
            assert before["controller"] == DEFAULT
        if row["case"] in ("default","edge"):
            assert row["baseline"]["semantic_sha256"] == item["semantic_sha256"]
    outer = read(D / "outer-chart.json")
    assert len(outer["rows"]) == 24 and outer["head"] == FIX
    for item in outer["rows"]:
        assert item["plugin_server_selector"] == {"app":"higress-plugin-server","higress":"higress-plugin-server"}
        if item["source"] == "fixed":
            assert item["pod"] == item["controller"]
    for v,expected in [("candidate",0),("baseline",1)]:
        run = read(D / "linux-render" / (v + ".json"))
        assert run["exit"] == expected and run["test_source"] == FIX
        assert run["git_revision"] == (OLD if expected else FIX)
    py = (D / "linux-render/candidate.log").read_text(encoding="utf-8")
    assert "helm-docs exact match" in py and "OK" in py
    go = read(D / "linux-go-tests.json")["tests"]
    assert go["baseline-focused"]["exit"] == 1
    assert all(v["expected_result_observed"] for v in go.values())
    assert go["candidate-package"]["pass_count"] == 64 and go["candidate-package"]["skip_count"] == 0
    cmd = read(D / "native/command.json")
    assert cmd["tested"] == FIX and cmd["exit"] == 0 and cmd["failed"] == cmd["skipped"] == 0
    log = (D / "native/go-test.log").read_text(encoding="utf-8")
    for t in ["TestGatewaySelectorFromChart/blue","TestGatewaySelectorFromChart/default",
              "TestConvertBuiltinInferenceEndpointPicker/app","TestConvertBuiltinInferenceEndpointPicker/higress"]:
        assert log.count("--- PASS: " + t + " ") == 2, t
    print("PASS  64 six-location rows, 24 chart integrations, Linux Python/Helm and Go")

def verify_state(state, label, selector, expected_hash):
    assert state["pod_label"] == label and state["controller"]["selector_value"] == selector
    assert state["workload"]["selector"]["matchLabels"].get("higress") == label
    assert state["service"]["selector"].get("higress") == label
    assert state["aligned"] == (label == selector)
    assert state["mounted_wasm_sha256"] == expected_hash
    assert state["service"]["ready_endpoints"]
    assert all(ep["pod_uid"] == state["gateway"]["uid"] for ep in state["service"]["ready_endpoints"])
    ids = state["gateway"]["images"] + state["controller"]["images"]
    images = read(D / "image-digests.json")
    assert len(ids) == 3
    for im in ids:
        assert im["ready"] and im["image"].endswith(":2.2.8")
        assert images[im["image"]]["linux_amd64_manifest"] in im["imageID"], im

def verify_http(path, plugin, working):
    ev = read(path / "result.json")
    observations = read(path / "responses.json")
    samples = read(path / "counters-per-request.json")
    cfg = read(path / "config-extract.json")
    assert len(samples) == len(observations) == (5 if plugin else 1)
    assert ev["all_passed"] == working
    for r,stats in zip(observations,samples):
        assert r["method"] == "GET" and r["path"] == "/foo"
        assert r["headers"] == {"Host":"foo.com","User-Agent":"BaiduMobaider/1.1.0"}
        if working:
            assert r["status"] == 200
            body = json.loads(r["response_body"])
            assert body["pod"].startswith(BACKEND + "-") and body["namespace"] == "higress-conformance-infra"
            assert body["path"] == "/foo" and body["host"] == "foo.com"
            assert r["response_headers"].get("cache-control") == ("max-age=3600" if plugin else None)
            if plugin:
                assert stats["ecds_rejections"][KEY] == 0 and stats["xds_connected"] == 1
        else:
            assert r["status"] is None and r.get("error")
    if not working:
        assert ev["elapsed_s"] >= 120 and not cfg["active"] and not cfg["routes"]
        assert not cfg["ecds"] and all(s["ecds_rejections"] is None for s in samples)
        return
    assert not cfg["warming"] and not cfg["rejected"]
    assert any(x["address"].get("port_value") == 80 for x in cfg["active"])
    assert any("foo.com" in x["host"] and x["match"].get("path") == "/foo" and BACKEND in x["action"] for x in cfg["routes"])
    refs = {ref for li in cfg["active"] for ref in li["ecds_references"]}
    extensions = [x for x in cfg["ecds"] if x["name"] in refs and x["name"].endswith("higress-system.cache-control")]
    if plugin:
        assert len(extensions) == 1 and WASM in extensions[0]["files"]
        assert not extensions[0]["error_state"] and ev["envoy"]["ecds_update_rejected"][KEY] == 0
    else:
        assert not extensions

def verify_clusters():
    wasm = read(D / "wasm-build.json")
    assert wasm["source"] == OLD and wasm["result"] == "PASS"
    module = wasm["sha256"]
    images = set()
    for before in [True, False]:
        for blue in [True, False]:
            mode = ("before" if before else "after") + ("-blue" if blue else "-default")
            group = D / "kind" / ("final-" + mode)
            env = read(group / "environment.json")
            removed = read(group / "cleanup.json")
            assert removed["name"] == env["name"] and removed["removed"]
            assert read(group / "initial/forwards.json")["all_stopped"]
            assert env["wasm_sha256"] == module and env["kubernetes"] == "v1.30.0"
            release = read(group / "install/release.json")
            assert release["source"] == (OLD if before else FIX)
            assert release["sha256"] == digest(D / "inputs" / ("blue.yaml" if blue else "default.yaml"))
            initial = read(group / "install/state.json")
            verify_state(initial, "blue" if blue else DEFAULT, "blue" if blue and not before else DEFAULT, module)
            images.add(tuple(sorted((x["image"],x["imageID"].split("@")[-1]) for x in
                                    initial["gateway"]["images"] + initial["controller"]["images"])))
            for stage in ["control","plugin"]:
                verify_http(group / stage, stage == "plugin", not (before and blue))
            if mode == "before-blue":
                failure_log = (group / "initial/forward-80.txt").read_text(encoding="utf-8")
                assert "connection refused" in failure_log.lower()
                target = read(group / "upgrade/release.json")
                assert target["source"] == FIX and target["sha256"] == release["sha256"]
                fixed = read(group / "upgrade/state.json")
                verify_state(fixed, "blue", "blue", module)
                assert all(read(group / "upgrade/comparison.json")["checks"].values())
                assert fixed["workload"] == initial["workload"]
                assert fixed["controller"]["uid"] != initial["controller"]["uid"]
                assert fixed["gateway"]["uid"] == initial["gateway"]["uid"]
                assert read(group / "upgrade/forwards.json")["all_stopped"]
                verify_http(group / "upgrade", True, True)
    assert len(images) == 1
    print("PASS  Four fresh installs and one in-place upgrade with matching image digests and Wasm bytes")

def verify_migrations():
    base = D / "kind/legacy-both"
    checks = read(base / "migration-results.json")
    assert read(base / "cleanup.json")["removed"] and len(checks) == 10
    triggers = set()
    for row in checks:
        assert row["head"] == FIX and row["base"] == OLD
        tag = row["kind"].lower() + "-" + row["case"] + ("-podlabels" if row["extra_pod_labels"] else "")
        place = base / "matrix" / tag
        triggers.add(tag)
        assert digest(D / "inputs" / (tag + ".yaml")) == row["input_sha256"]
        assert row["immutable_error"] and row["service_uid_preserved"]
        assert "field is immutable" in (place / "attempt/upgrade-error.txt").read_text(encoding="utf-8")
        assert row["service_changed_during_failed_upgrade"] and row["after_failed_upgrade_ready"] == 0
        assert len({row["old_uid"],row["recreated_uid"],row["rolled_back_uid"]}) == 3
        expect = {"zero":"0","false":"false","null":DEFAULT,"empty":DEFAULT}[row["case"]]
        assert row["label"] == row["controller"] == expect
        assert row["old_label"] == ("shadow" if row["extra_pod_labels"] else None)
        assert row["restored_old_selector_and_label"] and row["requests_with_cache"] == 5
        states = [read(place / stage / "state.json") for stage in ["original","recover","recreate","rollback"]]
        assert len({s["service"]["uid"] for s in states}) == 1
        assert all(s["service"]["ready_endpoints"] for s in states)
        assert states[0]["workload"] == states[1]["workload"]
        assert states[0]["workload"]["selector"] == states[-1]["workload"]["selector"]
        assert "higress" not in states[0]["workload"]["selector"]["matchLabels"]
        assert states[2]["workload"]["selector"]["matchLabels"]["higress"] == expect
        assert states[2]["service"]["selector"]["higress"] == expect
        if row["extra_pod_labels"]:
            assert states[2]["gateway"]["labels"]["team"] == "infra"
        assert read(place / "recreate/forwards.json")["all_stopped"]
        guards = read(place / "guard/guard-result.json")
        assert all(g["exit"] and not g["subsequent_line_ran"] for g in guards)
        verify_http(place / "recreate", True, True)
    assert triggers == {k+"-"+v for k in ["deployment","daemonset"]
                        for v in ["empty","null","zero","false","empty-podlabels"]}
    uid_checks = read(base / "live-uid-check/results.json")
    assert {g["kind"] for g in uid_checks} == {"Deployment","DaemonSet"}
    assert all(g["exit"] == 1 and "UID" in g["result"] and not g["mutation_reached"]
               and not g["next_command_ran"] for g in uid_checks)
    print("PASS  Eight legacy migrations and two Pod-label conflicts, with failed upgrades, recovery, recreation and rollback")

if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run Python without -O so all assertions are checked.")
    verify_index()
    verify_tests()
    verify_clusters()
    verify_migrations()
