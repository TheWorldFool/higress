# Higress PR #5615 verification

[Pull request](https://github.com/higress-group/higress/pull/5615) · [Original runtime results](verification/README.md) · [Reproduction guide](verification/REPRODUCE.md) · [Checks after DCO sign-off](signoff-check.json)

The PR commit was amended to include the author's DCO sign-off. The parent, Git tree and all eleven changed file hashes are identical. The [original inventory](verification/data/patch.json) records the tested revision, its tree and SHA-256 for every changed file. The original archive and runtime records remain unchanged.

| Revision | Git object |
| --- | --- |
| Parent | `6bfed3cca17398308f2ffda19337a876aa5520af` |
| Runtime and Linux Go tests | `1d1495e844bc6a922b0cc109795813ed28fc1070` |
| PR after sign-off | [`ae1f567f896ade1209596260c70a30bd21232a68`](https://github.com/TheWorldFool/higress/commit/ae1f567f896ade1209596260c70a30bd21232a68) |
| Tree shared by both candidate commits | `8d85e0a96f470cbf486fc336a82735d8964eb219` |

## Verify the PR checkout

Run these commands from the signed checkout. They also work if only the signed commit and its parent are available.

```bash
set -euo pipefail
head=ae1f567f896ade1209596260c70a30bd21232a68
test "$(git rev-parse HEAD)" = "$head"
test "$(git rev-parse HEAD^)" = "6bfed3cca17398308f2ffda19337a876aa5520af"
test "$(git rev-parse 'HEAD^{tree}')" = "8d85e0a96f470cbf486fc336a82735d8964eb219"
git diff --check HEAD^ HEAD
```

The additional comparison `git diff --exit-code 1d1495e844bc6a922b0cc109795813ed28fc1070 ae1f567f896ade1209596260c70a30bd21232a68` exited 0 with no differences. For a live rerun on the signed checkout, set the `head=` line at the start of the reproduction guide to the PR commit above. Use the original `base` and all other inputs unchanged.

## Checks after sign-off

The 80 Python/Helm renders, two strict Helm lint checks and offline verification of all 507 listed files passed on Windows amd64. See [commands, versions and outputs](signoff-check.json). The original Linux Go and kind runs were performed on the pre-sign-off commit. They were not repeated for the metadata-only amendment.

[Original verification archive](https://raw.githubusercontent.com/TheWorldFool/higress/6a5aacd4960084a851a012183afbdcf9f2147950/higress-5580-verification.zip) SHA-256 `945090741d1fdeb0d528b85701975da4cadf24ae271ea634b2dff3e40850e615`.

[Checks after sign-off](signoff-check.json) SHA-256 `ff166fe001422bcc1aa65a3b52333386ca12fd58d36be4c8d26e43638eadf1dc`.
