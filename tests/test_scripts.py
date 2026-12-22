"""Developer scripts that write files answer --help without writing anything."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
OUTPUTS = {
    "make_icon": ["packaging/icon.icns", "packaging/icon.ico"],
    "codegen_proto": ["src/chattersyn/services/youtube/stream_list_pb2.py",
                      "src/chattersyn/services/youtube/stream_list_pb2_grpc.py"],
    "gen_emoji_data": ["src/chattersyn/assets/emoji.json"],
    "gen_notices": [],
}


def _mtime(path: Path) -> int | None:
    """The file's modification time; None when it doesn't exist (the icons are git-ignored)."""
    return path.stat().st_mtime_ns if path.exists() else None


@pytest.mark.parametrize("script", sorted(OUTPUTS))
def test_help_prints_usage_and_writes_nothing(script, tmp_path):
    """--help prints the script's docstring, exits 0 and leaves its outputs alone."""
    if script == "make_icon" and importlib.util.find_spec("PIL") is None:
        pytest.skip("Pillow is installed only for builds")
    outputs = [ROOT / name for name in OUTPUTS[script]]
    before = [_mtime(path) for path in outputs]
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / f"{script}.py"), "--help"],
                            cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert "usage" in result.stdout.lower()
    assert list(tmp_path.iterdir()) == []
    assert [_mtime(path) for path in outputs] == before
