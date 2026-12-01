# Source a local copy at config/env.sh after setting your own paths and services.
# No API credentials belong in tracked files.
export HEXASHELL_ROBOCASA_PYTHON=/path/to/robocasa-venv/bin/python
export HEXASHELL_ROBOCASA_SPLIT=pretrain
export HEXASHELL_API_BASE=https://api.example.com/v1
export HEXASHELL_MODEL=your-planner-model
export HEXASHELL_API=responses
export HEXASHELL_SAM3_URL=http://127.0.0.1:18300

# Policy v2 gRPC service and its generated Python protocol definitions.
export RLDX_BACKEND_ENDPOINT=127.0.0.1:50051
export RLDX_POLICY_ROOT=/path/to/lerobot_distributed

# Monitor inherits the planner's API/key/model unless overridden with:
# HEXA_MONITOR_BASE_URL, HEXA_MONITOR_MODEL, HEXA_MONITOR_API,
# HEXA_MONITOR_API_KEY (supply through your local environment or secret manager).
# The planner also reads OPENAI_API_KEY, or the private file named by
# HEXASHELL_API_KEY_FILE. Never commit that file.
