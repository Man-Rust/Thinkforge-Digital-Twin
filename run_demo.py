"""Launch ThinkForge's SCADA or existing Streamlit interface.

The SCADA gateway owns its PLC connection, polling loop, historian writes, and
live-cell thread. The legacy Streamlit path keeps its existing bridge poller.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Sequence
from urllib.parse import urljoin
from urllib.request import urlopen

ROOT_DIR = Path(__file__).resolve().parent
CONTRACT_PATH = ROOT_DIR / "config" / "contract.json"
DEFAULT_DB_PATH = ROOT_DIR / "data" / "thinkforge.db"
DEFAULT_HOST = "127.0.0.1"
STARTUP_TIMEOUT_S = 12.0
REQUIRED_FILES = (
    "run_demo.py",
    "config/contract.json",
    "sim/factory.py",
    "sim/live_cell.py",
    "optimizer/__init__.py",
    "data/db.py",
    "bridge/plc_bridge.py",
    "bridge/mock_plc.py",
    "scada/server.py",
    "scada/static/index.html",
    "scada/static/styles.css",
    "scada/static/app.js",
    "scada/static/factory_canvas.js",
    "dashboard/app.py",
    "plc/main_plc.st",
    "visual/worlds/thinkforge_factory.wbt",
)
REQUIRED_DEPENDENCIES = (
    ("SimPy", "simpy"),
    ("NumPy", "numpy"),
    ("pandas", "pandas"),
    ("SciPy", "scipy"),
    ("Matplotlib", "matplotlib"),
    ("DEAP", "deap"),
    ("OR-Tools", "ortools"),
    ("pyModbusTCP", "pyModbusTCP"),
    ("Streamlit", "streamlit"),
    ("Plotly", "plotly"),
    ("Starlette", "starlette"),
    ("Uvicorn", "uvicorn"),
)
EXPECTED_COILS = {
    "System_Start": 0,
    "Conveyor_Run": 1,
    "AI_Apply_Cmd": 2,
    "AI_Speed_Rejected": 3,
    "E_Stop": 8,
    "Fault_S2": 9,
    "Part_Exit_Pulse": 10,
}
EXPECTED_REGISTERS = {
    "AI_Proposed_Speed": 1024,
    "Active_Speed": 1025,
    "Production_Count": 1026,
}


class LaunchError(RuntimeError):
    """A requested application stack could not be started safely."""


def load_contract() -> dict:
    with CONTRACT_PATH.open("r", encoding="utf-8") as file:
        return json.load(file)


def _detect_lan_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        return None
    return None


def get_modbus_settings(contract: dict | None = None) -> tuple[str, int]:
    cfg = contract or load_contract()
    modbus = cfg["modbus"]
    host = os.environ.get("THINKFORGE_MODBUS_HOST", str(modbus["host"])).strip() or str(modbus["host"])
    port = int(os.environ.get("THINKFORGE_MODBUS_PORT", modbus["port"]))
    if not 1 <= port <= 65535:
        raise ValueError(f"Invalid Modbus port: {port}")
    return host, port


def check_port(host: str, port: int, timeout: float = 0.25) -> bool:
    """Return whether a TCP listener accepts connections at host:port."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _free_tcp_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def _process_options() -> dict:
    options: dict = {"cwd": str(ROOT_DIR)}
    if os.name == "nt":
        options["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        options["start_new_session"] = True
    return options


def _stop_process(process: subprocess.Popen, timeout_s: float = 4.0) -> None:
    """Ask one owned child to exit, then escalate only against that child."""
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            process.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            process.send_signal(signal.SIGINT)
        process.wait(timeout=timeout_s)
        return
    except (AttributeError, OSError, subprocess.TimeoutExpired):
        pass
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=timeout_s)


def _spawn(
    command: Sequence[str],
    env: dict[str, str],
    process_factory: Callable[..., subprocess.Popen],
) -> subprocess.Popen:
    return process_factory(
        list(command),
        env=env,
        **_process_options(),
    )


def _wait_for_port(
    host: str,
    port: int,
    process: subprocess.Popen,
    label: str,
    timeout_s: float,
) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        return_code = process.poll()
        if return_code is not None:
            raise LaunchError(f"{label} exited during startup (exit code {return_code}).")
        if check_port(host, port):
            return
        time.sleep(0.1)
    raise LaunchError(f"Timed out waiting for {label} at {host}:{port}.")


class _ModuleScriptParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.module_scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "script":
            return
        values = dict(attrs)
        if values.get("type") == "module" and values.get("src"):
            self.module_scripts.append(str(values["src"]))


def _http_get(url: str, timeout: float = 3.0) -> tuple[int, str, bytes]:
    with urlopen(url, timeout=timeout) as response:
        return (
            int(response.status),
            str(response.headers.get("Content-Type", "")),
            response.read(),
        )


def verify_scada_http(base_url: str) -> dict:
    """Verify root, requested root asset aliases, APIs, MIME types, and imports."""
    required = {
        "/": "text/html",
        "/styles.css": "text/css",
        "/app.js": "javascript",
        "/factory_canvas.js": "javascript",
        "/static/styles.css": "text/css",
        "/static/app.js": "javascript",
        "/api/health": "application/json",
        "/api/experiments": "application/json",
    }
    payloads: dict[str, bytes] = {}
    result: dict = {"health": None, "module_count": 0}
    for path, expected_type in required.items():
        status, content_type, body = _http_get(urljoin(base_url.rstrip("/") + "/", path.lstrip("/")))
        media_type = content_type.split(";", 1)[0].strip().lower()
        if status != 200:
            raise LaunchError(f"HTTP {status} for {path}; expected HTTP 200.")
        if expected_type == "javascript":
            if media_type not in {"application/javascript", "text/javascript", "application/ecmascript", "text/ecmascript"}:
                raise LaunchError(f"Unexpected MIME type {content_type!r} for {path}.")
        elif media_type != expected_type:
            raise LaunchError(f"Unexpected MIME type {content_type!r} for {path}; expected {expected_type}.")
        payloads[path] = body
        print(f"[PASS] HTTP {path} ({media_type})")

    try:
        health = json.loads(payloads["/api/health"])
        experiments = json.loads(payloads["/api/experiments"])
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise LaunchError(f"SCADA returned invalid JSON: {exc}") from exc
    if health.get("ok") is not True:
        raise LaunchError("SCADA health route did not report ok=true.")
    if not isinstance(experiments, dict):
        raise LaunchError("SCADA experiments route did not return a JSON object.")
    result["health"] = health

    html = payloads["/"].decode("utf-8", errors="replace")
    parser = _ModuleScriptParser()
    parser.feed(html)
    if not parser.module_scripts:
        raise LaunchError("Dashboard HTML has no ES module entry script.")
    pending = [urljoin(base_url.rstrip("/") + "/", path) for path in parser.module_scripts]
    visited: set[str] = set()
    import_pattern = re.compile(r"\bfrom\s*[\"']([^\"']+)[\"']|\bimport\s*[\"']([^\"']+)[\"']")
    while pending:
        module_url = pending.pop()
        if module_url in visited:
            continue
        status, content_type, body = _http_get(module_url)
        media_type = content_type.split(";", 1)[0].strip().lower()
        if status != 200 or media_type not in {
            "application/javascript", "text/javascript", "application/ecmascript", "text/ecmascript"
        }:
            raise LaunchError(f"JavaScript module failed to load: {module_url} (HTTP {status}, {content_type}).")
        visited.add(module_url)
        source = body.decode("utf-8", errors="replace")
        for match in import_pattern.finditer(source):
            dependency = match.group(1) or match.group(2)
            if dependency.startswith(("./", "../")):
                pending.append(urljoin(module_url, dependency))
    result["module_count"] = len(visited)
    print(f"[PASS] Resolved {len(visited)} JavaScript module(s) from the served dashboard.")
    return result


def _wait_for_scada_http(
    base_url: str,
    process: subprocess.Popen,
    timeout_s: float,
) -> None:
    deadline = time.monotonic() + timeout_s
    last_error = "no health response received"
    health_url = urljoin(base_url.rstrip("/") + "/", "api/health")
    while time.monotonic() < deadline:
        return_code = process.poll()
        if return_code is not None:
            raise LaunchError(f"SCADA server exited during startup (exit code {return_code}).")
        try:
            status, content_type, body = _http_get(health_url, timeout=0.75)
            if status == 200 and content_type.lower().startswith("application/json"):
                health = json.loads(body)
                if health.get("ok") is True:
                    return
            last_error = f"HTTP {status} or invalid health response"
        except Exception as exc:
            last_error = str(exc)
        time.sleep(0.1)
    raise LaunchError(f"SCADA did not become ready at {health_url}: {last_error}.")


def _wait_for_http_root(
    base_url: str,
    process: subprocess.Popen,
    timeout_s: float,
    label: str,
) -> None:
    deadline = time.monotonic() + timeout_s
    root_url = urljoin(base_url.rstrip("/") + "/", "")
    last_error = "no HTTP response received"
    while time.monotonic() < deadline:
        return_code = process.poll()
        if return_code is not None:
            raise LaunchError(f"{label} exited during startup (exit code {return_code}).")
        try:
            status, _content_type, _body = _http_get(root_url, timeout=0.75)
            if status == 200:
                return
            last_error = f"HTTP {status}"
        except Exception as exc:
            last_error = str(exc)
        time.sleep(0.1)
    raise LaunchError(f"{label} did not become ready at {root_url}: {last_error}.")


def _monitor_processes(processes: list[tuple[str, subprocess.Popen]]) -> int:
    reported_mock_exit = False
    while True:
        for label, process in processes:
            return_code = process.poll()
            if return_code is not None:
                if label == "Mock PLC":
                    if not reported_mock_exit:
                        print(
                            "[WARN] Mock PLC process exited; SCADA remains available and will "
                            "reconnect if the configured Modbus listener returns."
                        )
                        reported_mock_exit = True
                    continue
                if label in {"SCADA server", "Streamlit dashboard"} and return_code == 0:
                    print(f"{label} exited normally.")
                    return 0
                raise LaunchError(f"{label} exited unexpectedly (exit code {return_code}).")
        time.sleep(0.2)


def launch_stack(
    mode: str,
    ui: str = "scada",
    port: int = 8080,
    db_path: Path | str = DEFAULT_DB_PATH,
    *,
    host: str = DEFAULT_HOST,
    plc_host: str | None = None,
    plc_port: int | None = None,
    process_factory: Callable[..., subprocess.Popen] | None = None,
    startup_timeout_s: float = STARTUP_TIMEOUT_S,
) -> int:
    if mode not in {"mock", "openplc"}:
        raise ValueError("mode must be 'mock' or 'openplc'")
    if ui not in {"scada", "streamlit"}:
        raise ValueError("ui must be 'scada' or 'streamlit'")
    if not 1 <= int(port) <= 65535:
        raise ValueError("HTTP port must be between 1 and 65535")

    app_host = (host or DEFAULT_HOST).strip() or DEFAULT_HOST
    probe_host = DEFAULT_HOST if app_host in {"0.0.0.0", "::"} else app_host
    base_url = f"http://{probe_host}:{int(port)}/"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    process_factory = process_factory or subprocess.Popen
    processes: list[tuple[str, subprocess.Popen]] = []

    try:
        cfg = load_contract()
        default_plc_host, default_modbus_port = get_modbus_settings(cfg)
        plc_host = (plc_host or default_plc_host).strip() or default_plc_host
        modbus_port = int(plc_port) if plc_port is not None else default_modbus_port
        env["THINKFORGE_MODBUS_HOST"] = plc_host
        env["THINKFORGE_MODBUS_PORT"] = str(modbus_port)
        env["THINKFORGE_DB_PATH"] = str(Path(db_path).resolve())
        if check_port(probe_host, int(port)):
            raise LaunchError(
                f"HTTP port {port} is already in use. Choose another --port; no existing process was stopped."
            )
        if mode == "mock":
            if plc_host not in {"127.0.0.1", "localhost"}:
                raise LaunchError(
                    f"Mock PLC only binds locally; use --mode openplc to connect to remote PLC {plc_host}:{modbus_port}."
                )
            if check_port(plc_host, modbus_port):
                raise LaunchError(
                    f"Modbus port {plc_host}:{modbus_port} is already in use. "
                    "Mock mode will not attach to or stop an unknown PLC process."
                )
            mock_path = ROOT_DIR / "bridge" / "mock_plc.py"
            mock = _spawn([sys.executable, str(mock_path)], env, process_factory)
            processes.append(("Mock PLC", mock))
            _wait_for_port(plc_host, modbus_port, mock, "Mock PLC", startup_timeout_s)
            print(f"[PASS] Mock PLC ready at {plc_host}:{modbus_port}.")
        elif ui == "streamlit" and not check_port(plc_host, modbus_port):
            raise LaunchError(
                f"OpenPLC Runtime is unavailable at {plc_host}:{modbus_port}. "
                "Start the configured Runtime, or select --mode mock."
            )

        if ui == "scada":
            if mode == "openplc" and not check_port(plc_host, modbus_port):
                print(
                    f"[WARN] OpenPLC Runtime is unavailable at {plc_host}:{modbus_port}; "
                    "the dashboard will remain available and show PLC OFFLINE."
                )
            command = [
                sys.executable,
                "-m",
                "scada.server",
                "--mode",
                mode,
                "--host",
                app_host,
                "--port",
                str(int(port)),
                "--modbus-port",
                str(modbus_port),
                "--db-path",
                str(Path(db_path).resolve()),
            ]
            if plc_host != DEFAULT_HOST:
                command.extend(["--modbus-host", plc_host])
            app_process = _spawn(command, env, process_factory)
            processes.append(("SCADA server", app_process))
            _wait_for_scada_http(base_url, app_process, startup_timeout_s)
            http_result = verify_scada_http(base_url)
            health = http_result["health"]
            if mode == "openplc" and not health.get("plc_connected"):
                print(
                    f"[WARN] PLC remains OFFLINE at {plc_host}:{modbus_port}. "
                    "Check that the configured OpenPLC Runtime is running the ThinkForge contract program."
                )
            print(f"Dashboard: {base_url}")
            if app_host in {"0.0.0.0", "::"}:
                lan_ip = _detect_lan_ip()
                if lan_ip:
                    print(f"LAN Dashboard (private Wi-Fi/hotspot): http://{lan_ip}:{int(port)}/")
                    print(f"Webots Remote Telemetry Env: THINKFORGE_SCADA_URL=http://{lan_ip}:{int(port)}")
            print("SCADA owns the only PLC polling loop for this application.")
        else:
            # Keep the historian poller used by the original Streamlit launch.
            bridge_path = ROOT_DIR / "bridge" / "plc_bridge.py"
            bridge_process = _spawn([sys.executable, str(bridge_path)], env, process_factory)
            processes.append(("Streamlit historian bridge", bridge_process))
            streamlit_command = [
                sys.executable,
                "-m",
                "streamlit",
                "run",
                str(ROOT_DIR / "dashboard" / "app.py"),
                "--server.address",
                app_host,
                "--server.port",
                str(int(port)),
                "--server.headless",
                "true",
            ]
            app_process = _spawn(streamlit_command, env, process_factory)
            processes.append(("Streamlit dashboard", app_process))
            _wait_for_http_root(base_url, app_process, startup_timeout_s, "Streamlit dashboard")
            print(f"Streamlit dashboard: {base_url}")

        print("Press Ctrl+C here to stop ThinkForge.")
        return _monitor_processes(processes)
    except KeyboardInterrupt:
        print("\nShutting down ThinkForge stack cleanly...")
        return 0
    except (LaunchError, OSError, ValueError) as exc:
        print(f"[FAIL] {exc}")
        return 1
    finally:
        for _label, process in reversed(processes):
            _stop_process(process)


def _report(status: str, label: str, detail: str = "") -> None:
    suffix = f" : {detail}" if detail else ""
    print(f"[{status}] {label}{suffix}")


def _check_contract() -> None:
    contract = load_contract()
    modbus = contract["modbus"]
    if str(modbus["host"]) != DEFAULT_HOST:
        raise ValueError(f"expected Modbus host {DEFAULT_HOST}, found {modbus['host']}")
    if int(modbus["port"]) != 1502:
        raise ValueError(f"Modbus port differs from the established contract: {modbus['port']}")
    if modbus["coils"] != EXPECTED_COILS:
        raise ValueError("coil addresses differ from the established Modbus contract")
    if modbus["holding_registers"] != EXPECTED_REGISTERS:
        raise ValueError("holding-register addresses differ from the established contract")
    limits = contract["safety_limits_mm_s"]
    expected_limits = {"min_speed": 100, "max_speed": 600, "default_speed": 350}
    if limits != expected_limits:
        raise ValueError(f"safety limits differ from the established contract: {limits!r}")


def _check_import(label: str, module_name: str) -> None:
    importlib.import_module(module_name)


def _database_smoke_check() -> None:
    from data.db import init_db

    with tempfile.TemporaryDirectory(prefix="thinkforge-check-") as temp_dir:
        db_path = Path(temp_dir) / "check.sqlite3"
        init_db(db_path)
        connection = sqlite3.connect(db_path)
        try:
            names = {
                row[0]
                for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        finally:
            connection.close()
        if not {"telemetry", "events", "optimizer_runs"}.issubset(names):
            raise RuntimeError("isolated historian is missing an expected table")


def _seeded_twin_smoke_check() -> str:
    from sim.factory import generate_order, run_simulation

    order = generate_order(200, seed=42)
    deterministic = run_simulation(order, conveyor_speed_m_s=0.35, noise=False)
    noisy = run_simulation(order, conveyor_speed_m_s=0.35, noise=True, seed=99)
    denominator = float(noisy["throughput_pph"])
    if denominator <= 0:
        raise RuntimeError("seeded noisy simulation returned non-positive throughput")
    error_pct = abs(float(noisy["throughput_pph"]) - float(deterministic["throughput_pph"])) / denominator * 100.0
    if error_pct >= 5.0:
        raise RuntimeError(f"seeded twin validation error was {error_pct:.2f}% (limit 5.0%)")
    return f"seeded 200-part model validation error {error_pct:.2f}% (<5.0%); smoke output, not production data"


def _optimizer_smoke_check() -> str:
    from optimizer import run_optimizer
    from sim.factory import generate_order

    contract = load_contract()
    limits = contract["safety_limits_mm_s"]
    order = generate_order(200, seed=42)
    results = []
    for method in ("ga", "ortools"):
        result = run_optimizer(order, method=method)
        speed = int(result["best_speed_mm_s"])
        if not int(limits["min_speed"]) <= speed <= int(limits["max_speed"]):
            raise RuntimeError(f"{method} smoke result proposed out-of-contract speed {speed} mm/s")
        results.append(f"{result['strategy']} returned a safe {speed} mm/s proposal")
    return "; ".join(results) + "; generated smoke output, not a production claim"


def probe_mock_plc(
    host: str,
    timeout_s: float = 4.0,
    process_factory: Callable[..., subprocess.Popen] | None = None,
) -> None:
    """Start the existing mock at a temporary free port and verify its socket."""
    mock_path = ROOT_DIR / "bridge" / "mock_plc.py"
    if not mock_path.is_file():
        raise FileNotFoundError(mock_path)
    test_port = _free_tcp_port(host)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    env["THINKFORGE_MODBUS_PORT"] = str(test_port)
    factory = process_factory or subprocess.Popen
    options = _process_options()
    process = factory(
        [sys.executable, str(mock_path)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **options,
    )
    try:
        _wait_for_port(host, test_port, process, "Mock PLC readiness probe", timeout_s)
    finally:
        _stop_process(process)


def run_health_check() -> int:
    print("=== ThinkForge Integration Health Check ===\n")
    totals = {"PASS": 0, "FAIL": 0, "SKIP": 0}

    def check(label: str, operation: Callable[[], object], success: str = "ready") -> bool:
        try:
            detail = operation()
        except Exception as exc:
            _report("FAIL", label, str(exc))
            totals["FAIL"] += 1
            return False
        if detail is None or detail is True:
            detail = success
        _report("PASS", label, str(detail))
        totals["PASS"] += 1
        return True

    def python_version() -> str:
        version = sys.version_info
        if version < (3, 10):
            raise RuntimeError(f"Python 3.10+ required; found {version.major}.{version.minor}")
        return f"Python {version.major}.{version.minor}.{version.micro}"

    check("Python version", python_version)
    for label, module_name in REQUIRED_DEPENDENCIES:
        check(f"Dependency {label}", lambda name=module_name: _check_import(label, name))

    missing = [relative for relative in REQUIRED_FILES if not (ROOT_DIR / relative).is_file()]
    if missing:
        _report("FAIL", "Repository files", "missing: " + ", ".join(missing))
        totals["FAIL"] += 1
    else:
        _report("PASS", "Repository files", f"{len(REQUIRED_FILES)} required files present")
        totals["PASS"] += 1

    check("Frozen integration contract", _check_contract)
    for label, module_name in (
        ("SimPy simulator import", "sim.factory"),
        ("Optimizer import", "optimizer"),
        ("Live Cell import", "sim.live_cell"),
        ("SCADA server import", "scada.server"),
    ):
        check(label, lambda name=module_name: _check_import(label, name))
    check("Seeded SimPy twin smoke run", _seeded_twin_smoke_check)
    check("Optimizer safety smoke run", _optimizer_smoke_check)
    check("Isolated SQLite database initialization", _database_smoke_check)
    check("Mock PLC readiness", lambda: probe_mock_plc(str(load_contract()["modbus"]["host"])))

    plc_dir_ready = (ROOT_DIR / "plc").is_dir() and (ROOT_DIR / "plc" / "main_plc.st").is_file()
    if plc_dir_ready:
        _report("PASS", "PLC folder readiness", "PLC source and folder are present")
        totals["PASS"] += 1
    else:
        _report("FAIL", "PLC folder readiness", "PLC folder or main_plc.st is missing")
        totals["FAIL"] += 1
    webots_ready = (ROOT_DIR / "visual").is_dir() and (ROOT_DIR / "visual" / "worlds").is_dir()
    if webots_ready:
        _report("PASS", "Webots folder readiness", "visual/worlds is present")
        totals["PASS"] += 1
    else:
        _report("FAIL", "Webots folder readiness", "visual/worlds is missing")
        totals["FAIL"] += 1

    _report("SKIP", "OpenPLC runtime/program test", "external runtime was not started or verified by check mode")
    totals["SKIP"] += 1
    _report("SKIP", "Webots runtime test", "Webots is external and was not started by check mode")
    totals["SKIP"] += 1
    print(f"\nSummary: {totals['PASS']} PASS, {totals['FAIL']} FAIL, {totals['SKIP']} SKIP")
    return 1 if totals["FAIL"] else 0


def _port_argument(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("port must be an integer") from exc
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be between 1 and 65535")
    return port


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ThinkForge Digital Twin launcher")
    parser.add_argument(
        "--mode",
        choices=("check", "mock", "openplc"),
        default="check",
        help="check the installation, or launch with mock/OpenPLC (default: check)",
    )
    parser.add_argument(
        "--ui",
        choices=("scada", "streamlit"),
        default="scada",
        help="dashboard interface (default: scada)",
    )
    parser.add_argument("--port", type=_port_argument, default=8080, help="HTTP port (default: 8080)")
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help="HTTP bind address (default: 127.0.0.1; use 0.0.0.0 on a trusted private LAN)",
    )
    parser.add_argument(
        "--plc-host",
        default=None,
        help="Override PLC Modbus host (default: THINKFORGE_MODBUS_HOST or contract 127.0.0.1)",
    )
    parser.add_argument(
        "--plc-port",
        type=_port_argument,
        default=None,
        help="Override PLC Modbus port (default: THINKFORGE_MODBUS_PORT or contract 1502)",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="SQLite database path for SCADA (default: data/thinkforge.db)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.mode == "check":
        return run_health_check()
    return launch_stack(
        args.mode,
        args.ui,
        args.port,
        args.db_path,
        host=args.host,
        plc_host=args.plc_host,
        plc_port=args.plc_port,
    )


if __name__ == "__main__":
    raise SystemExit(main())
