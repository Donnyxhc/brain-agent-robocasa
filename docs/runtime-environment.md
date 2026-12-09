# JIYI-OGH runtime environment and resource evidence

Audit date: 2026-12-01. This document contains deployment metadata only. It does
not bundle credentials, internal addresses, machine-specific paths, or experiment
results. No simulation episodes or paid inference calls were run for this audit.

Release update: 2026-12-09. Team confirmations below supplement the original
2026-12-01 inspection; they are not newly collected server-side evidence.

## Evidence levels

- **Saved-run evidence:** selected episode settings, a Monitor event, the saved
  simulator environment file, and a resume launcher from the completed runs.
- **Current-machine evidence:** installed packages, import locations, source
  checkouts, the running SAM3 process, NVIDIA driver/GPU queries, and local files
  inspected on the audit date. These observations are not a historical freeze.
- **Reference configuration:** versions in the upstream setup files or external
  model/service documentation. These are not automatically the evaluated setup.
- **Team confirmation:** information supplied by the submitting team, explicitly
  distinguished from direct inspection of the evaluation deployment.
- **Pending:** a fact that cannot yet be linked to the evaluated deployment.

## Host and Python environments

| Item | Value | Evidence |
| --- | --- | --- |
| OS | Ubuntu 24.04.4 LTS | Current machine, OS release file |
| Kernel | Linux `7.0.0-38-generic` | Current machine |
| GPU | NVIDIA GeForce RTX 5090, `32607 MiB` | Current machine, `nvidia-smi` |
| NVIDIA driver | `580.173.02` | Current machine, `nvidia-smi` |
| Agent Python | `3.11.15` | Current planner interpreter |
| Simulator Python | `3.12.13` | Current interpreter at the location named by the saved resume launcher |
| SAM3 Python | `3.11.15` | Interpreter used by the live SAM3 server |
| EGL configuration | `MUJOCO_GL=egl`, `PYOPENGL_PLATFORM=egl`, `PYTHONHASHSEED=0` | Saved simulator environment |

The planner environment's eight top-level package versions match `requirements.txt`:
NumPy `1.26.4`, OpenCV headless `4.11.0.86`, Pillow `13.0.0`, httpx `0.28.1`,
PyYAML `6.0.3`, websockets `17.3`, msgpack `1.2.3`, and pytest `9.1.1`.

The current simulator has MuJoCo `3.3.1`, NumPy `2.2.5`, RoboCasa `1.0.1`,
robosuite `1.5.2`, grpcio `1.82.1` and protobuf `7.35.1`. It also contains
`torch==2.7.0+cu128` and `torchvision==0.22.0+cu128`; their installation is not
evidence that geometric control or the remote VLA client requires local torch.
`scripts/setup/robocasa-requirements.txt` is the inherited simulator dependency
list, not a newly captured lock of this whole conda environment.

## Simulator source revisions

| Component | Imported checkout inspected on 2026-12-01 | Upstream reference pin in the exported setup metadata |
| --- | --- | --- |
| [RoboCasa](https://github.com/robocasa/robocasa) | `be22d659b02db8f6d7f3a3c3edc742934fdcbaae` | `b4684e6ee37d377cc392e98302a6b916d588b415` |
| [robosuite](https://github.com/ARISE-Initiative/robosuite) | `85abee228d1c43ab1939bce33028099945d453b4` | `5ce6643f3092639d08f7b0f90ed1c6a84f50552c` |

Import locations were resolved using the simulator interpreter, rather than
assuming that a `third_party` directory was the active package. Both inspected
commit IDs were confirmed available through the public GitHub commit API.
The robosuite checkout is clean. The RoboCasa checkout has two tracked local changes:

- `robocasa/__init__.py` also accepts NumPy 1.26.x; the inspected environment
  actually uses NumPy 2.2.5.
- `robocasa/wrappers/gym_wrapper.py` contains additional initialization,
  annotation and object-selection functionality. The exported HexaShell adapter
  creates its environment with `robosuite.make`, not this Gym wrapper.

Those machine-local wrapper changes are not copied into this core export. Their
presence is recorded so a bare commit is not mistaken for a full working-tree
snapshot. Establishing the exact source state used by every historical episode
still needs a contemporaneous environment/source capture.

The bundled RoboCasa patch was written for the reference profile. It includes
asset relocation and deterministic counter-geometry ordering changes. Applying
it to the inspected profile without a separate validation would create a new
configuration; the README therefore keeps the two profiles distinct.

## RoboCasa assets

The saved resume launcher points to the asset tree belonging to the independent
RoboCasa checkout. On the audit date this tree occupies `24,066,103,525` bytes
(about 24.1 GB, including directory entries), with:

```text
assets/
  arenas/
  box_links/
  fixtures/
  generative_textures/
  groot_dataset_assets/
  novel_instructions/
  objects/
    aigen_objs/
    lightwheel/
    objaverse/
  scenes/
  textures/
```

The pinned RoboCasa downloader obtains asset archives through its registry/Box
links. Source metadata and downloaded assets are separate resources. A Git commit
alone does not content-pin those archives. The original immutable asset archive
or a per-file checksum manifest has not been recovered. The directory byte count
is an inventory measurement, not an integrity check or a minimum disk requirement.

## SAM3 source, weights and CUDA

| Item | Recovered value |
| --- | --- |
| Public source | `facebookresearch/sam3` |
| Git commit | `660a5e9e1b8b4c02c0ad97229b88a09a6e4ff5b7` |
| Installed package | `sam3==0.1.0`, editable installation from that checkout |
| Model repository | `facebook/sam3` on Hugging Face |
| File used by the running server | `sam3.pt`, `3,450,062,241` bytes |
| Checkpoint SHA-256, recomputed from the file | `9999e2341ceef5e136daa386eecb55cb414446a00ac2b55eb2dfd2f7c3cf8c9e` |
| Model repository revision at original download | Pending; no download metadata recovered beside this checkpoint |
| PyTorch / torchvision | `2.7.0+cu128` / `0.22.0+cu128` |
| PyTorch CUDA runtime version | `12.8` |
| CUDA runtime package | `nvidia-cuda-runtime-cu12==12.8.57` |
| cuDNN | Runtime `90701` (9.7.1); package `nvidia-cudnn-cu12==9.7.1.26` |
| Triton | `3.3.0` |
| Current CUDA availability | `torch.cuda.is_available()` returned `True` |
| Compiled GPU architectures | Includes `sm_120` |

The running process's checkpoint argument was resolved before hashing. The source
commit is available on public GitHub. Its current local differences include an
optional FastAPI/uvicorn service dependency group, an example notebook, and extra
service/test files. No tracked `sam3/` package modifications were reported. Our
export uses `services/sam3_server.py`, which is its own HTTP service and does not
depend on the additional FastAPI service package.

Other inspected SAM3 environment versions: NumPy `1.26.4`, Pillow `13.0.0`, timm
`1.0.31`, einops `0.8.2`, pycocotools `2.0.11`, psutil `7.2.2`, ftfy `6.1.1`,
iopath `0.1.10`, Hugging Face Hub `2.4.0`, regex `2026.11.9`, tqdm `4.70.1`, and
setuptools `80.10.2`. These are observed versions, not a fully tested new lockfile.

`nvcc` was unavailable in the inspected shell and absent at the checked standard
CUDA locations. A system CUDA Toolkit version is therefore unknown. The CUDA
version above comes from the torch build/runtime, not the compatibility version
printed in an `nvidia-smi` header. No new model load or GPU inference was performed.

## XR1 service and protocol

The local service documentation names
[XiaomiRobotics/Xiaomi-Robotics-1-RoboCasa365](https://huggingface.co/XiaomiRobotics/Xiaomi-Robotics-1-RoboCasa365).
A complete local checkpoint exists and its Hugging Face download metadata records
revision `3a6d0293bfa90759d34a7fc48c2c62413cd7bcf4`. That revision was also confirmed
available through the public Hugging Face API. The local model card identifies
the license as Apache-2.0.

| Weight file | Bytes | ETag from local download metadata |
| --- | ---: | --- |
| `model-00001-of-00003.safetensors` | 4,990,499,880 | `5c9412f29facda098d5dcf1a58c06830edeeba7c0c59799480dd28b35c3fcc53` |
| `model-00002-of-00003.safetensors` | 4,999,627,848 | `72884ec9b026794df9e3b5c1eb75341e503ae94f0e2555d1178157e3290b7f7d` |
| `model-00003-of-00003.safetensors` | 116,305,608 | `5859c4408351a0b894c6175cf6f7a41e5e431637517a1d45587ad94f03d29cac` |

These are cached download ETags, not newly computed checksums of the weight
shards. A local checkpoint inventory alone does not establish which files the
remote evaluation service actually loaded. The submitting team subsequently
confirmed that evaluation used revision
`3a6d0293bfa90759d34a7fc48c2c62413cd7bcf4` without weight changes. This resolves
the reported checkpoint identity, but an independently inspected server manifest
and file hashes remain unavailable.

The checkpoint includes custom Transformers code, tokenizer files and action
normalization configuration. Its model card specifies a reference stack of Python
3.11, PyTorch 2.8.0, Transformers 4.57.1 and FlashAttention 2. The local adapter
documentation has a separate Python 3.12 setup recipe. Neither is treated as
the actual evaluated server environment without a deployment record. Model/processor
loading requires the checkpoint's custom code; no additional Qwen download is
specified for this complete checkpoint.

The inspected Policy v2 protocol checkout reports commit
`51d59f3e7543d4c83ab5018e1fceaff862dcbba0` with local changes and additional service
files. This is a provenance identifier, not a public server distribution link.
The inspected `proto/policy_pb2.py` has recomputed SHA-256:

```text
713e442d6672e9f70bf1afa68a0d83e5b8577a3f79b47772ca4a2f428aa92459
```

The client needs that compatible generated protocol, grpcio and protobuf. It
uses `/lerobot_distributed.policy.Policy/` RPCs `GetSpec`, `OpenSession`, `Reset`,
`SelectAction`, and `CloseSession`. Its contract is `xr1`, 16 state values, 12
action values, and cameras `robot0_agentview_left`, `robot0_eye_in_hand`, and
`robot0_agentview_right`. The client sends 256-by-256 RGB observations. The server
package, container, checkpoint binding, attention backend and actual CUDA stack
must be supplied by the service owner. No undocumented launch command is assumed.

## Planner and Monitor

Selected saved runs with and without skills record `api=responses`,
`model=gpt-6-astra`, `reasoning_effort=xhigh`, `max_tokens=8192` and `stream=true`.
A sampled saved Monitor event also records `gpt-6-astra`, Responses and prompt
version `hexashell-gripper-v2-staged`.

The adapter defaults to Monitor reasoning `medium`, `max_tokens=4096`, a
90-second request timeout and two retries, subject to `HEXA_MONITOR_*` overrides.
These latter values are code defaults, not fully recovered per-run effective
settings. The submitting team identified [Wangsu](https://www.wangsu.com/) as the
planner API relay. The upstream model provider and immutable model-version
mapping are not independently verified; Monitor-specific deployment details
still need confirmation. The public website is not an API base URL. API keys
and private endpoints belong in local configuration only. This exported
implementation has no local distilled Monitor checkpoint requirement.

## Handoff checklist

Ask the service/environment owner for the following deployment artifacts:

1. The exact XR1 server source commit plus local patch, or container image digest;
   its launch command and matching Policy protobuf/schema release.
2. Server-side evidence supporting the team's confirmed evaluation checkpoint
   revision and unchanged weights: file hashes, processor/normalization
   configuration, and any model-code changes.
3. The XR1 server's GPU, driver, Python, PyTorch/CUDA/cuDNN, FlashAttention or eager
   backend, package lock, and batching/action-history configuration.
4. A historical environment/source snapshot confirming the simulator imports,
   local patches and driver used for the final runs, plus an immutable asset
   archive or checksum manifest. The current inspection alone cannot prove this.
5. The original SAM3 model download revision and the planner/Monitor provider's
   exact model-version mapping and effective settings. The SAM3 file hash,
   source commit and current service environment are already recorded above.

No account passwords or API keys are needed in this repository for this handoff.
