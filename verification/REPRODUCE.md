# Reproducing the checks

The shipped `verify.py` reads the evidence only. These commands rerun the tests on a disposable Linux amd64 machine with Docker, Go 1.26.10, Helm 3.17.3, helm-docs 1.14.2, Python 3.12, PyYAML 6.0.3, kind 0.23.0, kubectl, jq and Mike Farah yq v4. Run the first block from the candidate checkout. Set `evidence` to this extracted directory. The parent Git object and the candidate must both be available.

## Source and regression tests

```bash
set -euo pipefail
umask 077
root=$PWD
base=6bfed3cca17398308f2ffda19337a876aa5520af
head=1d1495e844bc6a922b0cc109795813ed28fc1070
test "$(git rev-parse HEAD)" = "$head"
test "$(git rev-parse HEAD^)" = "$base"
test -d "$evidence/data/inputs"
work=$(mktemp -d)
old=$work/old
git worktree add --detach "$old" "$base"
git submodule update --init
git diff --check "$base" "$head"
python3 -m venv "$work/venv"
source "$work/venv/bin/activate"
python3 -m pip install PyYAML==6.0.3
python3 tools/hack/test_gateway_selector.py
if (cd "$old" && python3 "$root/tools/hack/test_gateway_selector.py"); then
  echo "Expected baseline selector failures" >&2
  exit 1
fi
helm lint ./helm/core --kube-version 1.30.0 --strict
helm lint ./helm/core --kube-version 1.30.0 --strict \
  --set gateway.kind=DaemonSet --set gateway.labels.higress=false \
  --set gateway.podLabels.higress=custom --set gateway.metrics.enabled=true
helm-docs -c "$PWD/helm/higress" -f ../core/values.yaml
git diff --exit-code -- helm/higress/README.md
make prebuild
go test -tags=helm_selector -count=1 -v ./pkg/ingress/config \
  -run '^(TestGatewaySelectorFromChart|TestConvertBuiltinInferenceEndpointPicker)$'
go test -tags=helm_selector -count=1 -v ./pkg/ingress/config
CGO_ENABLED=0 go test -c -tags=helm_selector -mod=readonly -trimpath \
  -o "$work/config.test" ./pkg/ingress/config
if (cd "$old/pkg/ingress/config" &&
  "$work/config.test" -test.v -test.count=1 -test.timeout=5m \
  -test.run='^(TestGatewaySelectorFromChart|TestConvertBuiltinInferenceEndpointPicker)$'); then
  echo "Expected the old blue argument to fail" >&2
  exit 1
fi
```

The negative Go run must fail at `TestGatewaySelectorFromChart/blue` with the old namespace-based value. A missing executable or other setup failure is inconclusive. The test consumes the chart relative to its working directory. [Six-location rows](data/six-locations.json) include the exact Helm argument arrays, supplied YAML mappings, expected strings, parsed selectors and normalized document hashes. A `-f -` argument means the recorded values were passed on standard input. [Outer-chart rows](data/outer-chart.json) include the nested key names. Supply the pinned [console chart](data/console-chart.json) alongside the local core subchart for umbrella renders.

## Real gateway traffic

Build the same fixture once and reuse it for all runs. Image pulls below use public tags if absent. Compare tag, platform manifest and configuration digests against [image-digests.json](data/image-digests.json) before proceeding. The recorded run preloaded validated linux/amd64 archives with `kind load image-archive`. Loading Docker images with identical content works as well. If a tag has moved, stop and retrieve the pinned manifest.

```bash
inputs=$evidence/data/inputs
module=plugins/wasm-go/extensions/cache-control
(cd "$old/$module" && GOOS=wasip1 GOARCH=wasm CGO_ENABLED=0 \
  go build -mod=readonly -trimpath -buildmode=c-shared -o plugin.wasm .)
wasm_sha=37de705bfb4b750e13883d5eeb59c5cb860f8c8cf837676ffb120175f7fe292f
test "$(sha256sum "$old/$module/plugin.wasm" | cut -d' ' -f1)" = "$wasm_sha"
PLUGIN_DIR="$old/plugins" yq '.nodes[0].extraMounts[0].hostPath = strenv(PLUGIN_DIR)' \
  "$inputs/kind.yaml" > "$work/kind.yaml"
registry=higress-registry.cn-hangzhou.cr.aliyuncs.com/higress
for image in higress:2.2.8 gateway:2.2.8 pilot:2.2.8 echo-server:1.3.0; do
  ref=$registry/$image
  docker image inspect "$ref" >/dev/null 2>&1 || docker pull --platform linux/amd64 "$ref"
  id=$(docker image inspect "$ref" --format '{{.Id}}')
  jq -e --arg r "$ref" --arg id "$id" \
    '.[$r] | [.tag_digest, .linux_amd64_manifest, .configuration_digest] | index($id) != null' \
    "$evidence/data/image-digests.json" >/dev/null
done
```

Run the following in a subshell once per scenario, assigning `scenario` to `before-blue`, `after-blue`, `before-default` or `after-default`. Use free loopback ports. Each case gets its own kubeconfig, cluster and output directory. The archived [commands](data/kind/final-before-blue/commands.jsonl) use dynamically chosen ports.

```bash
(
set -euo pipefail
case "$scenario" in
  before-blue|before-default) chart=$old/helm/core ;;
  after-blue|after-default) chart=$root/helm/core ;;
  *) exit 2 ;;
esac
ns=higress-system
out=$(mktemp -d "$work/$scenario.XXXXXX")
export KUBECONFIG=$out/kubeconfig
cluster=hg5603-$scenario-$(date +%s)-$$
if kind get clusters | grep -Fxq "$cluster"; then exit 2; fi
admin=0
http=0
stop_forward() {
  if (( $1 > 0 )); then kill "$1" 2>/dev/null || true; wait "$1" 2>/dev/null || true; fi
}
cleanup() {
  stop_forward "$admin"
  stop_forward "$http"
  kind delete cluster --name "$cluster" --kubeconfig "$KUBECONFIG"
}
trap cleanup EXIT
kind create cluster --name "$cluster" --config "$work/kind.yaml" \
  --image kindest/node:v1.30.0@sha256:047357ac0cfea04663786a612ba1eaba9702bef25227a794b52890dd8bcd692e \
  --kubeconfig "$KUBECONFIG" --wait 180s
test "$(kubectl config current-context)" = "kind-$cluster"
for image in higress:2.2.8 gateway:2.2.8 pilot:2.2.8 echo-server:1.3.0; do
  kind load docker-image "$registry/$image" --name "$cluster"
done
values="$inputs/${scenario#*-}.yaml"
helm install higress "$chart" --create-namespace -n "$ns" -f "$values" --wait --timeout 5m
rollout() {
  for name in higress-controller higress-gateway; do
    kubectl -n "$ns" rollout status "deployment/$name" --timeout=5m
  done
}
rollout
kubectl apply -f "$inputs/backend.yaml"
kubectl -n higress-conformance-infra rollout status deployment/infra-backend-v1 --timeout=5m
kubectl apply -f "$inputs/Ingress.yaml"
pod=$(kubectl -n "$ns" get pods -l app=higress-gateway -o jsonpath='{.items[0].metadata.name}')
kubectl -n "$ns" exec "$pod" -c higress-gateway -- cat "/opt/$module/plugin.wasm" > "$out/mounted.wasm"
cmp "$old/$module/plugin.wasm" "$out/mounted.wasm"
kubectl -n "$ns" port-forward --address 127.0.0.1 "pod/$pod" 11500:15000 >"$out/admin.log" 2>&1 &
admin=$!
for i in $(seq 1 50); do grep -q 'Forwarding from' "$out/admin.log" && break; sleep 0.2; done
probe() {
  local id=$1
  stop_forward "$http"
  kubectl -n "$ns" port-forward --address 127.0.0.1 svc/higress-gateway 18080:80 >"$out/$id-forward.log" 2>&1 &
  http=$!
  for i in $(seq 1 50); do grep -q 'Forwarding from' "$out/$id-forward.log" && break; sleep 0.2; done
  grep -q 'Forwarding from' "$out/$id-forward.log" || return 2
  curl --noproxy '*' -sS --max-time 8 -H 'Host: foo.com' -A 'BaiduMobaider/1.1.0' \
    -D "$out/$id-headers" -o "$out/$id-body" http://127.0.0.1:18080/foo 2>"$out/$id-errors"
}
sample() {
  local phase=$1 attached=$2 start=$SECONDS n=0 good=0 id
  while (( SECONDS - start < 120 )); do
    n=$((n+1))
    id=$phase-probe-$n
    if probe "$id" && grep -Eq '^HTTP/[^ ]+ 200' "$out/$id-headers" &&
       jq -e '.pod | startswith("infra-backend-v1-")' "$out/$id-body" >/dev/null; then
      if [[ "$attached" == yes ]] && grep -Eiq '^cache-control: max-age=3600[[:space:]]*$' "$out/$id-headers"; then good=1; break; fi
      if [[ "$attached" == no ]] && ! grep -Eiq '^cache-control:' "$out/$id-headers"; then good=1; break; fi
    fi
    sleep 3
  done
  if [[ "$scenario" == before-blue && "$phase" != upgrade ]]; then
    test "$good" -eq 0
    grep -qi 'connection refused' "$out/$id-forward.log"
  else
    test "$good" -eq 1
  fi
  for n in $(seq 1 "$3"); do
    id=$phase-check-$n
    if [[ "$good" == 1 ]]; then
      probe "$id"
      grep -Eq '^HTTP/[^ ]+ 200' "$out/$id-headers"
      jq -e '.pod | startswith("infra-backend-v1-")' "$out/$id-body" >/dev/null
      if [[ "$attached" == yes ]]; then
        grep -Eiq '^cache-control: max-age=3600[[:space:]]*$' "$out/$id-headers"
      elif grep -Eiq '^cache-control:' "$out/$id-headers"; then exit 1; fi
    else
      probe "$id" || true
      grep -qi 'connection refused' "$out/$id-forward.log"
    fi
    curl --noproxy '*' -fsS http://127.0.0.1:11500/stats >"$out/$id-stats"
    if [[ "$attached" == yes && "$good" == 1 ]]; then
      grep -Eq '^extension_config_discovery.*cache-control\.update_rejected: 0$' "$out/$id-stats"
    fi
  done
  curl --noproxy '*' -fsS http://127.0.0.1:11500/config_dump >"$out/$phase-dump.json"
  kubectl -n "$ns" get deployment/higress-gateway -o json |
    jq '{uid:.metadata.uid,selector:.spec.selector}' > "$out/$phase-gateway.json"
  kubectl -n "$ns" get pods -o json |
    jq '[.items[]|{uid:.metadata.uid,labels:.metadata.labels,images:[.status.containerStatuses[].imageID]}]' >"$out/$phase-pods.json"
  kubectl -n "$ns" get deployment/higress-controller -o json |
    jq '[.spec.template.spec.containers[].args[]? | select(startswith("--gatewaySelector"))]' >"$out/$phase-args.json"
}
sample control no 1
kubectl apply -f "$inputs/WasmPlugin.yaml"
sample plugin yes 5
if [[ "$scenario" == before-blue ]]; then
  helm upgrade higress "$root/helm/core" -n "$ns" -f "$values" --wait --timeout 5m
  rollout
  sample upgrade yes 5
  diff -u "$out/plugin-gateway.json" "$out/upgrade-gateway.json"
fi
)
```

Inspect only the active listener state in each dump. Look for the exact path `/foo` under host `foo.com` targeting `infra-backend-v1`, and the HTTP filter's config-discovery name matching the ECDS entry with the mounted cache-control filename. Treat missing reject metrics separately. If install fails, collect Pod status and events for image pull errors, then the controller Pod's `discovery` logs. Raw dumps and Helm backups can contain private data. Keep them local.

## Legacy releases

Use a separate disposable cluster created as above, with no outside traffic. The [migration command log](data/kind/legacy-both/commands.jsonl) records the exact run. Use one fresh release per row, installed from the old core chart with the corresponding `data/inputs/deployment-*.yaml` or `daemonset-*.yaml` file. The two `*-podlabels.yaml` files add the conflict case. Load the shared backend once.

1. Follow the candidate `helm/core/README.md` read-only preflight. Compare both the workload and Service selectors. For the failure test only, issue the same `helm upgrade` in the disposable cluster before recreation. Verify the immutable selector error and save the Service selector and ready endpoint count. Restore revision 1 with `helm rollback higress 1 -n higress-system --wait --timeout 5m`.
2. Rerun the preflight for the new deployed revision. Ensure that only the expected key is added. With all traffic isolated, follow the release, UID, ownership and selector guards, remove only the test workload, then run the documented upgrade. Check both rollouts and the new endpoint's Pod UID.
3. Apply the Ingress and WasmPlugin inputs and run five checks as above. Remove those test fixtures. To rehearse rollback, verify ownership and the changed UID and selector again. Only in this isolated release, remove the conflicting replacement and roll back to revision 1. Verify the old selector, original Pod label behavior and ready Service endpoint. Uninstall this test release before the next case. Delete the named temporary cluster when complete.

Clean up the baseline worktree after all runs. The local Wasm build creates one untracked artifact in this temporary worktree. Remove only that file after confirming its checksum and check the worktree state before removing it.

```bash
test "$(sha256sum "$old/$module/plugin.wasm" | cut -d' ' -f1)" = "$wasm_sha"
rm -- "$old/$module/plugin.wasm"
git worktree remove "$old"
```

The shell examples are portable equivalents of the orchestration. The actual Windows run used individual process arguments, guarded kubeconfigs and Python HTTP requests. Evidence redacts workspace prefixes, filters logs and excludes raw credential-bearing files.
