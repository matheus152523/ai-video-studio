import subprocess
import sys
from pathlib import Path


def test_benchmark_script_imports_api_from_an_unrelated_working_directory(tmp_path):
    repository_root = Path(__file__).resolve().parents[3]
    benchmark_script = repository_root / "scripts" / "benchmark_visual_analysis.py"

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import runpy, sys; runpy.run_path(sys.argv[1], run_name='benchmark_import_check')",
            str(benchmark_script),
        ],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.returncode == 0, result.stderr
