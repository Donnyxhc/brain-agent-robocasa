# Source config/env.sh from the repository root after setting your own services.
# No API credentials belong in tracked files.
AGENT_ROOT="${AGENT_ROOT:-$PWD}"
export HEXASHELL_PYTHON="$AGENT_ROOT/.venvs/hexashell/bin/python"
export HEXASHELL_ROBOCASA_PYTHON="$AGENT_ROOT/.venvs/robocasa/bin/python"
export HEXASHELL_ROBOCASA_ENV="$AGENT_ROOT/config/simulator.env"
export HEXASHELL_ROBOCASA_SPLIT=pretrain
export HEXASHELL_API_BASE=https://api.example.com/v1
export HEXASHELL_MODEL=your-planner-model
export HEXASHELL_API=responses
# The sampled saved planner settings use xhigh; confirm provider support.
export HEXASHELL_REASONING_EFFORT=xhigh
export HEXASHELL_MAX_TOKENS=8192
export HEXASHELL_SAM3_URL=http://127.0.0.1:18300
export SAM3_PYTHON="$AGENT_ROOT/.venvs/sam3/bin/python"
export SAM3_CHECKPOINT_PATH="$AGENT_ROOT/checkpoints/sam3.pt"

# This points at the default package asset folder used by the README recipe.
# Moving assets elsewhere requires support in the chosen RoboCasa revision.
export HEXA_ROBOCASA_ASSETS="$AGENT_ROOT/third_party/robocasa/robocasa/models/assets"

# Policy v2 gRPC service and its generated Python protocol definitions.
export RLDX_BACKEND_ENDPOINT=127.0.0.1:50051
export RLDX_POLICY_ROOT=/path/to/lerobot_distributed

# Monitor inherits the planner's API/key/model unless overridden with:
# HEXA_MONITOR_BASE_URL, HEXA_MONITOR_MODEL, HEXA_MONITOR_API,
# HEXA_MONITOR_API_KEY (supply through your local environment or secret manager).
# The planner also reads OPENAI_API_KEY, or the private file named by
# HEXASHELL_API_KEY_FILE. Never commit that file.
