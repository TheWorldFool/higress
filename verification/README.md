# Higress Helm gateway selector verification

[Proposal #5580](https://github.com/higress-group/higress/issues/5580) · [Design #5603](https://github.com/higress-group/higress/issues/5603) · [Implementation](https://github.com/higress-group/higress/issues/5603#issuecomment-8136972630) · [Verification](https://github.com/higress-group/higress/issues/5603#issuecomment-8136974547)

Run `python3 verify.py` in this directory with Python 3.10 or newer. This only reads local evidence and checks the inventory, hashes and assertions. [REPRODUCE.md](REPRODUCE.md) covers live reruns. The SHA-256 list covers each delivered file except the list itself. The outer archive has a separate digest.

## Result

The affected chart labeled the gateway Pod `blue` but passed `higress-system-higress-gateway` to the controller. The Pod and Service endpoint were ready. Envoy had a control-plane connection, zero active dynamic listeners, no route for the test host and no linked cache-control filter. A fresh loopback port forward on each retry reported a refused connection to port 80 inside the Pod namespace. No HTTP status was received.

The fixed chart passes the Pod label to the controller. The gateway served the expected backend without the cache header before binding the plugin. After binding, all five consecutive samples returned 200 from an `infra-backend-v1` Pod with `Cache-Control: max-age=3600`. The active HTTP filter referenced the ECDS configuration for the mounted Wasm module. The same checks passed after a Helm upgrade with the existing values.

| Fresh install | Before plugin | With plugin | Active route and linked cache filter after binding |
| --- | --- | --- | --- |
| [Baseline, default](data/kind/final-before-default/plugin/result.json) | 200, no cache header | 5/5 | Yes |
| [Baseline, blue](data/kind/final-before-blue/plugin/result.json) | Connection refused | 0/5 | No |
| [Candidate, default](data/kind/final-after-default/plugin/result.json) | 200, no cache header | 5/5 | Yes |
| [Candidate, blue](data/kind/final-after-blue/plugin/result.json) | 200, no cache header | 5/5 | Yes |
| [Blue upgrade](data/kind/final-before-blue/upgrade/result.json) | Plugin already installed | 5/5 | Yes |

[The blue upgrade](data/kind/final-before-blue/upgrade/comparison.json) retained the gateway workload, Pod and Service UIDs, the selector and the values. The controller Pod changed. The first successful probe was recorded at 03:25:01 UTC, about 31 seconds after rollout verification at 03:24:30 UTC on 2026-12-28. This is a sampled observation on a local cluster. It does not establish a production recovery bound or guarantee uninterrupted service.

The per-filter ECDS rejection counter was absent until the filter existed. Those samples are stored as JSON null. The counter was present and zero for every successful plugin check, including the five [post-upgrade samples](data/kind/final-before-blue/upgrade/counters-per-request.json). A numeric change from the missing pre-upgrade counter cannot be calculated. The [active configuration](data/kind/final-before-blue/upgrade/config-extract.json) showed the plugin path, the matching HTTP route, and no warming listener or rejected configuration.

## Breaking upgrade case

[Ten independent release histories](data/kind/legacy-both/migration-results.json) cover Deployment and DaemonSet for empty string, YAML null, numeric zero and boolean false, plus an empty label with an extra Pod label for each kind. The two extra cases used `gateway.podLabels.higress=shadow` and `team=infra`. Each case used a fresh Helm release in a dedicated migration cluster. The backend was shared within that cluster.

* Old releases lacked the workload and Service selector key. The extra Pod label could then supply `shadow` on the Pod alone.
* The deliberate in-place upgrade was rejected because `spec.selector` is immutable. The Service selector had already changed and its ready endpoint count fell from one to zero. A rollback restored the original state. Never use the deliberate failure as a production preflight.
* After rechecking the deployed revision, release ownership, UID and selector difference, only the gateway workload was recreated in this traffic-isolated environment. The Service UID stayed fixed. The new workload UID changed, the ready endpoint matched its Pod and all five requests passed with the plugin.
* The rollback rehearsal removed only the verified conflicting replacement, then restored revision 1. The original selectors, label behavior and ready endpoint returned with a third workload UID. Restoring the original state can restore the original routing problem.

For each case, see the rendered and live selector comparison, failed revision, recovery, recreated workload, request results and rollback under [matrix](data/kind/legacy-both/matrix). The invalid-backup controls check that failed prerequisites cannot fall through to a later command. [Dedicated UID checks](data/kind/legacy-both/live-uid-check/results.json) use complete backup copies with only the UID altered, live read commands and intercepted mutations.

## Source and test scope

| Input | Exact value |
| --- | --- |
| Baseline | `6bfed3cca17398308f2ffda19337a876aa5520af` |
| Candidate | `1d1495e844bc6a922b0cc109795813ed28fc1070` |
| Core chart and app images | 2.2.8 for the gateway, controller and pilot on both sides. See [image manifests](data/image-digests.json) and each install's recorded container imageID. |
| Host | Windows amd64 with Docker Desktop Linux containers. Engine 29.6.1, kind 0.23.0, Kubernetes v1.30.0 and kubectl v1.36.1. |
| Tooling | Helm 3.17.3, helm-docs 1.14.2, Python 3.12.16, PyYAML 6.0.3, Go 1.26.10, jq 1.8.1 and yq 4.47.2. |
| Gateway | Envoy 1.36.12. Version and filter configuration are recorded per cluster. |
| Wasm | [Build](data/wasm-build.json) from the baseline, SHA-256 `37de705bfb4b750e13883d5eeb59c5cb860f8c8cf837676ffb120175f7fe292f`. The gateway-mounted file was hashed again in every install and recreation. |

* [Six-location comparison](data/six-locations.json) checks 64 candidate renders and 20 baseline renders independently. The ordinary and renamed default cases retained equivalent parsed manifest hashes. [Linux test output](data/linux-render/candidate.log) covers 80 renders across 20 input rows, two workload kinds and monitoring enabled or disabled. The baseline intentionally fails this new suite. Failure counts include multiple assertions per input.
* [Linux Go execution](data/native/command.json) checks the exact head with seven pinned submodules, a local module proxy, the repository prebuild target and two Go test invocations. The full configuration package ran 64 tests and subtests without skips. The separate [baseline comparison](data/go-comparison/baseline-focused.log) uses the candidate tests against the old chart, showing the expected literal blue and the old controller value.
* [Outer chart](data/outer-chart.json) checks 24 combinations with plugin-server enabled. Core and umbrella charts use their respective values paths. The plugin-server workload and Service retained their own selectors. The [console 2.2.8 chart](data/console-chart.json) uses a fixed app label in its Prometheus job. This change does not alter that label. The [console source](data/related-higress-console.json) and [plugin-server source](data/related-plugin-server.json) were searched at the recorded commits. This is static coverage only. The plugin-server source check uses its recorded main revision, without claiming it is the image's source revision.
* The change is limited to the Helm chart, tests, CI and documentation. It does not change controller production code, validate arbitrary label formats, change the app selector or fix Ingress address reporting after a gateway rename. The supported null case is the nested key `gateway.labels.higress`. Replacing the entire labels mapping with null remains outside this fix.

## Evidence conventions

`commands.jsonl` records the executed command arguments in order, using a workspace placeholder. Cluster names, UIDs, timings and endpoint addresses refer to disposable local kind instances. Release records identify the code actually installed. Environment records capture the checkout at cluster creation, which can predate the final candidate. The initial rehearsal in the migration cluster is excluded from the reported matrix. The input files and all test results in the matrix are linked to the revisions actually used.

Controller, discovery and gateway logs contain selected relevant lines. Envoy records contain active listener, route, ECDS and metric extracts plus hashes of the full responses. Raw configuration dumps, credentials, Helm backups, kubeconfigs, private paths and email notifications are excluded. The evidence hash list covers the delivered extracts. It cannot reconstruct omitted raw data.
