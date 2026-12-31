"""Inspect source before building. Run all twelve examples outside the source checkout."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
out, prefix = (Path(v).resolve() for v in sys.argv[1:])
if out.is_relative_to(ROOT) or prefix.is_relative_to(ROOT) or prefix.exists():
    raise SystemExit("Use new external build and environment paths")
if os.name == "nt" and prefix.parent != Path("C:/Python"):
    raise SystemExit("Windows environments must reside in C:/Python")
out.mkdir(parents=True, exist_ok=False)
dist = out / "dist"
uv = os.environ.get("SS_BUILD_UV", "uv")
python = sys.executable
base = sys._base_executable
env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
env.update(UV_PROJECT_ENVIRONMENT=sys.prefix, MPLBACKEND="Agg")


def run(*cmd, cwd=ROOT):
    subprocess.run(cmd, cwd=cwd, env=env, check=True)


verify = ROOT / "tools/verify_distribution.py"
run(uv, "build", "--python", python, "--sdist", "--out-dir", dist)
run(python, "-B", verify, dist, "--source-only", "--record", out / "source.json")
sdist, = dist.glob("*.tar.gz")
run(uv, "build", "--python", python, "--wheel", sdist, "--out-dir", dist)
run(python, "-B", verify, dist, "--record", out / "distributions.json")
wheel, = dist.glob("*.whl")
lock = out / "runtime.txt"
run(uv, "export", "--locked", "--no-dev", "--no-emit-project", "--no-hashes",
    "--no-header", "--no-annotate", "--output-file", lock, "--quiet")
run(base, "-m", "venv", "--without-pip", prefix)
py = prefix / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
env["UV_PROJECT_ENVIRONMENT"] = str(prefix)
run(py, "-I", "-B", "-c", "import sys, encodings; print(sys.version,sys.prefix,sys.base_prefix);"
    "assert sys.version_info[:2]==(3,12) and sys.prefix!=sys.base_prefix", cwd=out)
run(uv, "pip", "install", "--python", py, "-c", lock, wheel, cwd=out)
run(uv, "pip", "check", "--python", py, cwd=out)
env["UV_OFFLINE"] = "1"
probe = """
import runpy,sys
from pathlib import Path
def deny(event, args):
    if event in {'socket.connect','socket.getaddrinfo','socket.sendto','socket.bind','socket.gethostbyname'}:
        raise RuntimeError('Offline examples only')
sys.addaudithook(deny)
import vol_trading_strats
origin = Path(vol_trading_strats.__file__).resolve()
if not origin.is_relative_to(Path(sys.prefix).resolve()) or "site-packages" not in origin.parts:
    raise SystemExit(f"Expected installed vol_trading_strats, found {origin}")
script = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(script.parent))
runpy.run_path(str(script), run_name="__main__")
if "_risk_premium" in sys.modules:
    helper = Path(sys.modules["_risk_premium"].__file__).resolve()
    if helper != script.with_name("_risk_premium.py"):
        raise SystemExit(f"Unexpected tutorial helper {helper}")
"""
for name in (
    "first_success", "multi_leg", "replay_portfolio", "execution_sensitivity",
    "inverse_straddles", "volatility_risk_premium", "skew_risk_premium", "convexity_risk_premium",
    "account_sizing", "delta_hedge", "portfolio_rolls", "perp_vs_futures",
):
    folder = out / "examples" / name
    folder.mkdir(parents=True)
    if name in {"volatility_risk_premium", "skew_risk_premium", "convexity_risk_premium"}:
        shutil.copyfile(ROOT / "examples" / "_risk_premium.py", folder / "_risk_premium.py")
    script = folder / (name + ".py")
    shutil.copyfile(ROOT / "examples" / script.name, script)
    result = subprocess.check_output([py, "-I", "-B", "-c", probe, script], cwd=folder, env=env)
    (out / (name + ".txt")).write_bytes(result)
    print(name, hashlib.sha256(result).hexdigest())
