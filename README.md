# RoboCasa Agent Core

Core implementation of our HexaShell-based RoboCasa agent: a language-model
planner, geometric primitives, local VLA execution, visual Monitor checkpoints,
and explicit object-location memory. This branch is a standalone source snapshot.

## Execution flow

1. The planner observes the scene and submits an initial target inventory.
2. Perception and geometric tools localize targets and prepare the robot pose.
3. `run_vla` executes a short instruction for a local contact operation.
4. For movable-object grasping, Monitor checks closure and then visual evidence
   of extraction before returning control to the planner. For placement, it
   reviews a proposed release before bounded stationary gripper opening.
5. The planner inspects the returned observations, updates its use of memory,
   and chooses transport, another local operation, or geometric recovery.

`arc` and `push_arc` fixture operations bypass the grasp/place Monitor. Monitor
approval is a local transition decision, not a complete-task success label.
The prompts specify the division of work; the runtime enforces selected
checkpoints, budgets, and control handoffs.

## Included code

| Path | Contents |
| --- | --- |
| `hexashell/runtime/`, `hexashell/kernel/` | Planner conversation, cell execution, budgets and feedback |
| `hexashell/benches/robocasa/` | RoboCasa adapter, primitives, VLA client, Monitor adapter, localization and memory |
| `hexashell/vision/`, `hexashell/motion/` | Shared perception and geometric control |
| `monitor/monitor/gate.py` | Monitor evidence/history recorder used by the adapter |
| `prompts/robocasa/`, `skills/robocasa/` | Runtime instructions and optional task skills |
| `services/sam3_server.py` | Segmentation service entry point; weights are external |
| `config/`, `scripts/` | Configuration examples, RoboCasa dependency pins and compatibility patches |
| `tests/` | Offline regression checks and fake simulator helpers |

The shared HexaShell package is retained to preserve its internal imports. This
snapshot packages the RoboCasa prompts and skills; other simulator deployments
are not set up here. Small URDF/mesh-derived robot geometry files are source
dependencies, not policy checkpoints.

Runtime skills are kept verbatim, including upstream task guidance and historical
annotations used in the prompt. Experiment reports, episode outputs, trajectories,
videos, private service configuration, credentials, policy weights, and simulator
asset bundles are excluded. No source-repository Git history is imported.

## Setup

Clone this branch and install the host-side dependencies in a Python environment:

```bash
git clone --branch core-code --single-branch https://github.com/Donnyxhc/brain-agent-paper.git brain-agent-core
cd brain-agent-core
python -m pip install -r requirements.txt
```

The following external components must already be installed or provisioned:

- A RoboCasa simulator environment with assets. The source pins are RoboCasa
  `b4684e6ee37d377cc392e98302a6b916d588b415` and robosuite
  `5ce6643f3092639d08f7b0f90ed1c6a84f50552c`. See
  `scripts/setup/robocasa-requirements.txt` and `THIRD_PARTY_VERSIONS.md`.
  For local checkouts placed at `third_party/robocasa` and
  `third_party/robosuite`, apply the supplied compatibility changes with
  `python scripts/patch_third_party.py`. These external checkouts are ignored
  by Git in this export, rather than included as submodules.
- A Policy v2-compatible XR1 service, with `grpcio`, `protobuf`, and the matching
  generated `proto/policy_pb2.py` available in the simulator environment.
  Set `RLDX_POLICY_ROOT` to the directory containing `proto/`, and
  `RLDX_BACKEND_ENDPOINT` to the service address. The service implementation and
  checkpoint are not bundled.
- A SAM3 service and its separately installed dependencies/weights. Its entry
  point is `python services/sam3_server.py --checkpoint /path/to/sam3.pt`.
- A planner API and a visual Monitor API. Monitor can reuse the planner's
  credentials/settings, or use `HEXA_MONITOR_*` overrides.

Use `config/env.example.sh` as the configuration reference. Keep machine settings
in ignored `config/env.sh`, and supply credentials through the environment or a
private API-key file outside this checkout. Set the actual planner model and API
endpoint before running; the checked-in values are placeholders. Run from the
repository root and pass the configuration path explicitly:

```bash
source config/env.sh
python -m hexashell.benches.run \
  --bench robocasa --task CloseFridge --seed 0 \
  --python "$HEXASHELL_ROBOCASA_PYTHON" \
  --config config/benches.yml --split pretrain \
  --set skills=true --out outputs/local
```

This is a source release with external runtime prerequisites, not a bundled
simulator or one-command evaluation environment.

## Offline checks

```bash
python -m compileall -q hexashell monitor services
python -m pytest -q
python -m hexashell.benches.run --help
```

`pytest.ini` selects the offline core suite. `tests/test_benches.py` is retained
as a helper dependency; its broader deployment tests are outside that selection.
Two additional integration tests are explicitly deselected because they require
the omitted results dashboard or RoboDojo-specific test helpers.
These checks use fakes or local test servers and do not run paid model calls or
robot episodes. Full simulation and live VLA/Monitor connectivity require the
external components above.

## Source and attribution

See `SOURCE_VERSION.json` for source revisions and the small export-only changes.
The original HexaShell `LICENSE`, `NOTICE`, and `THIRD_PARTY_VERSIONS.md` are
preserved. References in those upstream documents to omitted scripts, prompts,
or submodules describe the original distribution; they do not imply that those
artifacts are bundled in this branch. The Monitor evidence recorder is supplied
alongside the project-specific adapter; see `monitor/README.md` for its provenance.
