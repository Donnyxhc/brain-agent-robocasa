# JIYI-OGH: Observation-Guided Hybrid

JIYI-OGH (Observation-Guided Hybrid) is our HexaShell-based RoboCasa365 agent,
combining a language-model planner, geometric primitives, local VLA execution,
visual Monitor checkpoints, and explicit object-location memory. This repository
is a standalone code export, separate from the private manuscript and experiment
archives.

- Code: [Donnyxhc/Observation-Guided-Hybrid](https://github.com/Donnyxhc/Observation-Guided-Hybrid)
- Paper: [arXiv:2612.12633](https://arxiv.org/abs/2612.12633)
- Upstream framework: [HexaShell](https://github.com/HexaFuture/HexaShell)
- Base policy: Xiaomi-Robotics-1-RoboCasa365, with unchanged weights as
  confirmed by the submitting team; see the pinned checkpoint below.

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

The inherited Python package name `hexashell`, command entry points and
`HEXASHELL_*` configuration variables are retained for upstream compatibility;
they are not the JIYI-OGH project or repository name. This snapshot packages the
RoboCasa prompts and skills; other simulator deployments
are not set up here. Small URDF/mesh-derived robot geometry files are source
dependencies, not policy checkpoints.

Runtime skills are kept verbatim, including upstream task guidance and historical
annotations used in the prompt. Experiment reports, episode outputs, trajectories,
videos, private service configuration, credentials, policy weights, and simulator
asset bundles are excluded. No source-repository Git history is imported.

## Required resources

| Resource | Source and required files | Status |
| --- | --- | --- |
| RoboCasa365 and robosuite | Public source repositories plus the kitchen asset download below | Code revisions on the inspected machine are recorded below; the asset bundle has no frozen checksum manifest yet |
| SAM3 | [Source](https://github.com/facebookresearch/sam3), [weights](https://huggingface.co/facebook/sam3); `sam3.pt` | Source revision and the running service's checkpoint SHA-256 have been recovered |
| XR1 RoboCasa365 VLA | [XiaomiRobotics/Xiaomi-Robotics-1-RoboCasa365](https://huggingface.co/XiaomiRobotics/Xiaomi-Robotics-1-RoboCasa365); complete checkpoint, model/processor code, tokenizer and normalization configuration | The submitting team confirmed revision `3a6d0293bfa90759d34a7fc48c2c62413cd7bcf4` and unchanged weights; an independently inspected server deployment manifest is not yet available |
| XR1 Policy v2 service | Service implementation plus matching `proto/policy_pb2.py` | External prerequisite; this repository contains the client, not the server |
| Planner and visual Monitor | Image-capable model API, streaming Responses/tool support, credentials | Sampled saved records identify `gpt-6-astra` through Responses; provider-specific endpoint/access must be configured |

The current Monitor uses a model API. There is no separate local Monitor or
Qwen-8B checkpoint to download for this implementation. XR1 uses the complete
RoboCasa365 checkpoint, including its processor and tokenizer, rather than the
dual-arm `model_states.pt` artifact. See [environment and resource evidence](docs/runtime-environment.md)
for hashes, source revisions, and unresolved deployment details.

## Environment

The following values were **inspected on the experiment machine on 2026-12-01**.
They describe the environments currently present there, not an immutable capture
of every historical episode. Recorded planner settings and startup configuration
are distinguished from current-machine measurements in the linked evidence document.

| Component | Inspected environment |
| --- | --- |
| Host | Ubuntu 24.04.4 LTS; GeForce RTX 5090, 32607 MiB; NVIDIA driver `580.173.02` |
| Planner/agent | Python `3.11.15`, NumPy `1.26.4`; [host requirements](requirements.txt) |
| Simulator/client | Python `3.12.13`, MuJoCo `3.3.1`, NumPy `2.2.5`, `grpcio==1.82.1`, `protobuf==7.35.1` |
| SAM3 service | Python `3.11.15`, `torch==2.7.0+cu128`, `torchvision==0.22.0+cu128`, SAM3 `0.1.0`, timm `1.0.31` |
| SAM3 CUDA libraries | `torch.version.cuda == 12.8`; CUDA runtime package `12.8.57`; cuDNN `9.7.1` (package `9.7.1.26`) |
| Remote XR1 server | GPU, driver, CUDA/PyTorch build, container and launch configuration still need service-owner confirmation |

CUDA runtime, NVIDIA driver, and the CUDA Toolkit compiler are separate versions.
`nvcc` was not found in the inspected shell or standard CUDA paths, so we do not
claim a Toolkit version. The simulator uses MuJoCo/EGL rendering; the geometric
adapter does not require cuRobo or a local VLA model. Keep the host, simulator and
SAM3 environments separate because their NumPy requirements differ. The remote
VLA inference service has its own environment and GPU requirements.

## Installation

These steps reconstruct the inspected source/environment configuration. A clean,
end-to-end installation has not been rerun; exact historical reproduction still
depends on the pending items below. Linux, Git, Python 3.11 and 3.12 with `venv`,
EGL-capable NVIDIA drivers and OpenGL/EGL libraries are prerequisites. Install
`ffmpeg` when recording video. We have not established a minimum GPU-memory requirement.

### 1. Agent environment

```bash
git clone https://github.com/Donnyxhc/Observation-Guided-Hybrid.git
cd Observation-Guided-Hybrid
export AGENT_ROOT="$PWD"
python3.11 -m venv .venvs/hexashell
.venvs/hexashell/bin/python -m pip install -r requirements.txt
```

### 2. Simulator environment and assets

The inspected interpreter imports independent RoboCasa/robosuite checkouts at
the commits below. These differ from the **upstream reference pins** in
`THIRD_PARTY_VERSIONS.md`; those reference pins must not be described as the
verified experiment-machine revisions.

```bash
mkdir -p third_party
git clone https://github.com/robocasa/robocasa.git third_party/robocasa
git -C third_party/robocasa checkout --detach be22d659b02db8f6d7f3a3c3edc742934fdcbaae
git clone https://github.com/ARISE-Initiative/robosuite.git third_party/robosuite
git -C third_party/robosuite checkout --detach 85abee228d1c43ab1939bce33028099945d453b4

python3.12 -m venv .venvs/robocasa
.venvs/robocasa/bin/python -m pip install --upgrade pip setuptools wheel
.venvs/robocasa/bin/python -m pip install -r scripts/setup/robocasa-requirements.txt
.venvs/robocasa/bin/python -m pip install grpcio==1.82.1 protobuf==7.35.1
.venvs/robocasa/bin/python -m pip install --no-deps --no-build-isolation \
  -e third_party/robosuite -e third_party/robocasa
.venvs/robocasa/bin/python -m robocasa.scripts.download_kitchen_assets --type all
```

The downloaded assets belong under `third_party/robocasa/robocasa/models/assets`.
The inspected bundle occupies approximately **24.1 GB** uncompressed and includes
`scenes`, `fixtures`, `textures`, `generative_textures`, and
`objects/{objaverse,lightwheel,aigen_objs}`, plus repository-supplied metadata.
Allow additional disk space for download/extraction. These directories are not
part of the GitHub export. A current upstream download has not been verified to
be byte-identical to the historical bundle.

The inspected RoboCasa checkout also has local changes; see the evidence document.
The bundled `scripts/patch_third_party.py` targets the older reference commit
`b4684e6...`, so **do not apply it to the inspected-revision recipe above**.
An alternative reference-profile installation uses the pins and patches in
`THIRD_PARTY_VERSIONS.md`, with its own validation. Custom asset-root overrides
depend on the selected RoboCasa version/patches; the default package asset folder
is used in the commands above.

### 3. SAM3 service and checkpoint

```bash
git clone https://github.com/facebookresearch/sam3.git third_party/sam3
git -C third_party/sam3 checkout --detach 660a5e9e1b8b4c02c0ad97229b88a09a6e4ff5b7
python3.11 -m venv .venvs/sam3
.venvs/sam3/bin/python -m pip install --upgrade pip
.venvs/sam3/bin/python -m pip install torch==2.7.0 torchvision==0.22.0 \
  --index-url https://download.pytorch.org/whl/cu128
.venvs/sam3/bin/python -m pip install \
  numpy==1.26.4 pillow==13.0.0 timm==1.0.31 einops==0.8.2 \
  pycocotools==2.0.11 psutil==7.2.2 'setuptools<81'
.venvs/sam3/bin/python -m pip install -e third_party/sam3
mkdir -p checkpoints
.venvs/sam3/bin/hf download facebook/sam3 sam3.pt --local-dir checkpoints
sha256sum checkpoints/sam3.pt
```

Obtain access to the model repository according to its upstream terms. Installing
SAM3 source alone does not install the checkpoint. The inspected service uses a
**3,450,062,241-byte** `sam3.pt` with SHA-256:

```text
9999e2341ceef5e136daa386eecb55cb414446a00ac2b55eb2dfd2f7c3cf8c9e
```

The original Hugging Face revision for this file was not retained. Compare the
download against this hash; a mismatch means it is a different artifact and
must not be silently treated as the same checkpoint. The source commit is pinned;
the commands are not a complete transitive dependency lock.

### 4. XR1 checkpoint and Policy service

A local model snapshot has revision
`3a6d0293bfa90759d34a7fc48c2c62413cd7bcf4`, with three weight shards totaling
approximately **10.1 GB**. To obtain that identified snapshot:

```bash
.venvs/sam3/bin/hf download XiaomiRobotics/Xiaomi-Robotics-1-RoboCasa365 \
  --revision 3a6d0293bfa90759d34a7fc48c2c62413cd7bcf4 \
  --local-dir checkpoints/xr1-robocasa365
```

Download the complete repository: model code, processor, tokenizer, index and
normalization configuration are needed along with the weights. This download
does not start an inference service. The submitting team confirmed that the
evaluation service used this revision without weight changes. That confirmation
is distinct from an independently inspected server deployment manifest.

Obtain the matching Policy v2 server package/image, launch instructions and
`proto/policy_pb2.py` from the service owner. Set `RLDX_POLICY_ROOT` to the
directory containing `proto/`, and `RLDX_BACKEND_ENDPOINT` to its gRPC address.
The client validates policy type `xr1`, state dimension `16`, action dimension
`12`, and the RoboCasa left/wrist/right camera names. A generic HTTP model
endpoint or the checkpoint alone does not satisfy this interface. The matching
protocol file hash and the unresolved server requirements are listed in
[the evidence document](docs/runtime-environment.md#xr1-service-and-protocol).

## Configure and run

From the repository root, prepare the ignored machine configuration:

```bash
cp config/env.example.sh config/env.sh
cp config/simulator.env.example config/simulator.env
```

Set the actual planner endpoint/model, protocol directory and VLA service address
in `config/env.sh`, then source it. Supply credentials through your environment
or a private API-key file outside this checkout. `HEXASHELL_API_KEY_FILE` selects
that file; `OPENAI_API_KEY` is the fallback. Monitor can use separate
`HEXA_MONITOR_BASE_URL`, `HEXA_MONITOR_API_KEY`, `HEXA_MONITOR_MODEL` and
`HEXA_MONITOR_API` values, or inherit planner credentials/settings.

Sampled saved runs used Responses, `gpt-6-astra`, reasoning effort `xhigh`,
`max_tokens=8192` and streaming. Sampled Monitor events also name `gpt-6-astra`
and Responses; the adapter's default Monitor reasoning effort is `medium`.
These are recorded API identifiers/settings, not a guarantee that an arbitrary
provider exposes the same model or accepts the same reasoning value. Adjust the
configuration to the service actually provisioned.

The submitting team identified [Wangsu](https://www.wangsu.com/) as the API
relay used for the planner. This names the relay, not a verified upstream model
provider or immutable model revision. Actual API endpoints and credentials must
remain in private local configuration; the website above is not an API base URL.

Start SAM3 in a separate terminal from the same checkout:

```bash
export AGENT_ROOT="$PWD"
source config/env.sh
CUDA_VISIBLE_DEVICES=0 "$SAM3_PYTHON" services/sam3_server.py \
  --checkpoint "$SAM3_CHECKPOINT_PATH" --port 18300
```

With SAM3, the XR1 Policy service and the model APIs available:

```bash
export AGENT_ROOT="$PWD"
source config/env.sh
curl --noproxy '*' -fsS "$HEXASHELL_SAM3_URL/health"
test -f "$RLDX_POLICY_ROOT/proto/policy_pb2.py"
"$HEXASHELL_ROBOCASA_PYTHON" -c \
  'import mujoco, numpy, robocasa, robosuite; print(mujoco.__version__, numpy.__version__, robocasa.__version__, robosuite.__version__)'
"$HEXASHELL_PYTHON" -m hexashell.benches.run \
  --bench robocasa --task CloseFridge --seed 0 \
  --python "$HEXASHELL_ROBOCASA_PYTHON" \
  --env-file "$HEXASHELL_ROBOCASA_ENV" --egl 0 \
  --config config/benches.yml --split pretrain \
  --set skills=true --out outputs/local
```

Use `--set skills=false` to omit task-specific skills and `--record-video` to
enable recording with `ffmpeg`. Episode execution uses model/VLA services and
their budgets; the checks below do not. The localhost VLA endpoint in the
example is a placeholder, not a server automatically started by the agent.

## Items still needed

| Priority | Missing evidence or artifact |
| --- | --- |
| Required for service deployment | Policy v2 server source/image, exact launch command, matching protocol release and operational settings |
| Required for independently verifying the evaluated VLA | Server-side deployment manifest and file hashes supporting the team's confirmed revision and unchanged weights; processor/normalization configuration |
| Required for the remote environment record | Actual XR1 server GPU/driver, Python, PyTorch CUDA build, attention backend and dependency/container lock |
| Required for exact historical replay | Contemporaneous package/environment capture, simulator source/local-change snapshot and asset manifest or immutable archive |
| Useful provenance completion | SAM3's original model-download revision; its checkpoint SHA-256 and source commit are already known |

These gaps are kept explicit rather than filled with guessed versions. The code
and offline tests are available now; a fully specified one-command deployment
still requires the external server artifacts.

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
artifacts are bundled in this repository. The Monitor evidence recorder is supplied
alongside the project-specific adapter; see `monitor/README.md` for its provenance.
