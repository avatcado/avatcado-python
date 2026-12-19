# Releasing avatcado on PyPI

The [publisher](.github/workflows/publish.yml) is disabled by default. Pull requests, tags, pushes and GitHub releases cannot trigger a package upload. The [policy tests](.github/workflows/test-publisher.yml) use synthetic artifacts and do not contact PyPI.

## Check a release locally

Run `python3 -I -S -B .github/release/policy_checks.py`. The suite needs only the Python standard library. Follow the [distribution checks](CONTRIBUTING.md#verify-the-release-artifacts) for the actual package. Never supply an API token or application key.

The candidate must contain one `avatcado-X.Y.Z-py3-none-any.whl` and one `avatcado-X.Y.Z.tar.gz` for a stable version. CI builds and tests both files. Changing the publishing workflow also changes the source archive, so run those checks again after editing it.

## Configure release authority

1. Keep `RELEASE_ENABLED` unset while configuring protection. Protect `main`, require reviewed changes and successful CI, and restrict edits to the release policy, workflows and repository variables.
2. Restrict the dedicated `pypi` GitHub environment to the protected `main` branch. Exclude tags and other branches. Configure the [PyPI Trusted Publisher](https://docs.pypi.org/trusted-publishers/adding-a-publisher/) for the existing `avatcado` project, owner `avatcado`, repository `avatcado-python`, workflow `publish.yml` and environment `pypi`. Review existing grants and remove obsolete or broader trust before enabling the workflow.
3. Set `RELEASE_ACTOR_ID` to the numeric GitHub ID that dispatches approved releases. Set `RELEASE_APPROVER_ID` to the numeric ID of the account that writes the release status. Keep publishing tokens out of the repository and environment. Only the publisher job can request a short-lived identity.
4. Verify the approval service, protected installation checks and release recovery procedure. Enable publication by setting `RELEASE_ENABLED` to `true` only after all controls are in place.

## Release the reviewed bytes

After the merged pull request passes its required checks, the release service dispatches the workflow on current main. It supplies `commit`, `pr`, `run`, `wheel_artifact`, `wheel_digest`, `sdist_artifact`, `sdist_digest` and `version`. The digests are lowercase SHA-256 values of the distribution files. GitHub's artifact ZIPs have separate digests.

The latest `Avatcado release / pypi` status must approve those exact inputs on the current main commit. A grant expires after one hour. The workflow checks both artifact IDs, their common pull request run, the tested Git tree, the prior base and the pull request head. It inspects the package metadata and compares source and wheel modules without installing either file.

The protected job checks the files again, reads the registry and rechecks authorization. It stages only missing files in a new directory. The official PyPA action uses [Trusted Publishing and attestations](https://docs.pypi.org/attestations/producing-attestations/). The final check downloads each file from PyPI, verifies its digest and checks the [publication record](https://docs.pypi.org/api/integrity/) for the exact workflow, environment and file. The release service must still verify clean installations from the registry before promotion.

## Pause or recover

Disable the release service, set `RELEASE_ENABLED` to `false`, revoke outstanding grants and cancel queued or running jobs. If identity or repository control is in doubt, revoke the PyPI publisher too. A skipped job provides no release evidence.

After an interruption, check both public files and their provenance before dispatching again. Use a fresh grant and a new workflow dispatch. Re-running a previous job is blocked.

| Observed state | Recovery |
| --- | --- |
| Neither file exists | Publish the approved pair only while main, the verified run and both original artifacts still qualify. |
| One file exists and matches | The new dispatch verifies it and uploads only the missing file. |
| Both files match | The new dispatch verifies both and completes without uploading. |
| Any conflicting bytes, missing proof, unexpected file, yanked file or newer release | Stop and investigate. Wait for index propagation if needed. Never overwrite, delete or reuse an occupied release to force a retry. |
| Main advanced, the grant expired or CI artifacts expired | Restore the required evidence through review. Never substitute rebuilt files under an old approval. |

An upload can succeed before a network failure is reported. The workflow never treats an upload error as permission to resend the package. A rollback of source code cannot undo a public release.
