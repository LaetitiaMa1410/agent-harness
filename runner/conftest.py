# Unit tests use the runner DEFAULTS, not the config of whatever repo they run in.
import os
import tempfile

os.environ["AGENT_REPO_ROOT"] = tempfile.mkdtemp(prefix="agent-harness-test-")
