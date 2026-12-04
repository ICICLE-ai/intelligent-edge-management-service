# Jetson local UI with a live MVS camera

| Field | Value |
| --- | --- |
| Date | November 23–24, 2026 |
| Tester | Qifeng Chen |
| Pull request or issue | Agent local UI on `feature/agent-local-ui` |
| Commit SHA tested | Local changes on top of `dab77a8` |
| Overall result | Passed with the published camera image |

## Environment

| Item | Value |
| --- | --- |
| Control plane | IEMS running on a Mac |
| Device | Jetson AGX Xavier, JetPack 4, one GigE MVS camera and a directly attached monitor |
| Agent | `edge-agent-v2.5.3`, installed from the device-specific IEMS bundle |
| Python | Xavier system interpreter (`/usr/bin/python3`) |
| Browsers | IEMS in the Mac browser and the device console in the Xavier desktop browser |
| App and image | **Faux Weed MVS Local Preview**, `qifengchen1/faux-weed-mvs:jp4-local-dual-v1` |

## Scope

Deploy the app from the Mac, inspect it on the Xavier, and compare the local raw and processed camera views with the processed stream in IEMS.

## Preconditions

- The Xavier could reach the Mac's IEMS agent endpoint for enrollment, heartbeats, and deployment commands.
- The MVS camera was connected to the Xavier. The app had access to the camera and its model. MediaMTX was configured for playback in the Mac portal.

## Test cases

| Step | Expected | Actual | Result |
| --- | --- | --- | --- |
| Install the device bundle on the Xavier and deploy **Faux Weed MVS Local Preview** from the Mac. | The agent enrolls, pulls the image, and reports the container running. | On November 24 the agent enrolled at 11:27 and acknowledged `RUNNING` at 11:28 (Eastern time). | Pass |
| Open `http://127.0.0.1:8765` in the Xavier browser. | The operator can inspect the agent and the deployed app. | The console displayed the agent status, the running Faux Weed container, and its logs. | Pass |
| Switch the MVS camera between **Raw** and **Processed** on the Xavier monitor. | Raw shows the camera input. Processed shows the model output. | Both views displayed live frames from the same camera. | Pass |

## Edge cases

| Step | Expected | Actual | Result |
| --- | --- | --- | --- |
| Stop a running deployment, then restart the stopped deployment from IEMS. | The agent acknowledges both transitions. | On November 24 it reported `STOPPED` at 11:33, `RUNNING` after restart at 11:37, and `STOPPED` again at 11:38. | Pass |

## Failure cases

| Step | Expected | Actual | Result |
| --- | --- | --- | --- |
| Deploy with a local-only image tag that is missing on the Xavier. | The agent reports the image error to IEMS. | On November 23 it reported `FAILED` with `Docker image not present locally: iems/faux-weed-mvs:jp4-local-dual-v1`. After the app was configured with the published image, a subsequent deployment reported `RUNNING` at 16:01. | Pass |

## Regression check

The Mac portal played the processed MVS video through MediaMTX. The Xavier browser could select either view directly from the local camera pipeline, before streaming to MediaMTX.

## Evidence

The bench recording shared with the maintainers shows the Xavier preview and the Mac portal. The timestamps above come from enrollment events and agent acknowledgments recorded by the Mac control plane.

## Issues found

The initial image reference required an image already present on the Xavier. Using the published image listed above resolved the deployment failure.

## Not tested

Simultaneous capture from multiple physical cameras. The bench had one MVS camera.
