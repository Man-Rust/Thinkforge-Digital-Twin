# ThinkForge Multi-Laptop LAN & 3-Teammate Presentation Guide

Single-laptop defaults (`127.0.0.1:1502` Modbus, `127.0.0.1:8080` SCADA, local `data/thinkforge.db`) remain completely unchanged. Use this guide only on a **trusted private Wi-Fi network or mobile hotspot** during the live team demonstration.

## 1. Network Architecture (Private Hotspot / LAN Recommended)

- **Laptop 1 (Primary SCADA + AI Host — Linux/Fedora):**
  Runs `run_demo.py`, `scada/server.py` (single Modbus poller + 20 Hz Live Cell + SQLite WAL historian + offline 3D ROS-style WebGL Digital Twin), SimPy, DEAP GA, and OR-Tools.
- **Laptop 2 (Industrial PLC & Webots Workstation — Krish, Windows 11):**
  Runs Docker Desktop + OpenPLC Runtime v4.4.0 (`plc/main_plc.st` on port `1502`) and Webots R2025a (`visual/worlds/thinkforge_factory.wbt`) reading read-only telemetry from Laptop 1's SCADA API.
- **Laptop 3 (Historian / Telemetry Observer — Browser Only):**
  Opens `http://<SCADA_HOST_IP>:8080/` in any browser (zero local setup required) to present the SQLite WAL event log, Proposed vs. Active Speed historian, Modbus register map, and Experiment 4 safety proof.

> **Important Rules:** Never run two Modbus pollers against one PLC, never share a live SQLite `.db` file over a network folder, and never expose ports `1502` or `8080` to public networks.

## 2. Step-by-Step Startup Commands

### A. On Krish's Windows Laptop (OpenPLC + Webots)
1. Connect to the shared private hotspot/LAN and check your IPv4 address (`ipconfig`, e.g., `192.168.43.20`).
2. Ensure OpenPLC Runtime container exposes Modbus on the private LAN interface (host port `1502` -> container `502`), and allow inbound TCP `1502` on **Private** network profile only in Windows Defender Firewall.
3. Pull the latest repository so you get the redesigned industrial Webots world and remote HTTP telemetry adapter:
```powershell
git checkout main
git pull origin main
```
4. Launch Webots pointing to Laptop 1's SCADA URL (replace `<SCADA_IP>` with Laptop 1's LAN IP):
```powershell
$env:THINKFORGE_SCADA_URL="http://<SCADA_IP>:8080"
& "C:\Program Files\Webots\msys64\ucrt64\bin\webots.exe" visual\worlds\thinkforge_factory.wbt
```
   *(Unset `THINKFORGE_SCADA_URL` to revert to local `data/thinkforge.db` mode.)*

### B. On Laptop 1 (SCADA + 3D ROS Twin + AI Optimizers)
1. Connect to the same private hotspot/LAN and allow inbound TCP `8080` on the private zone if firewalld is active (`sudo firewall-cmd --add-port=8080/tcp`).
2. Launch the full stack targeting Krish's OpenPLC IP (replace `<KRISH_IP>`):
```bash
source .venv/bin/activate
python run_demo.py --mode openplc --ui scada --host 0.0.0.0 --plc-host <KRISH_IP> --plc-port 1502
```
   The terminal will print the exact `LAN Dashboard` URL and `THINKFORGE_SCADA_URL` value for teammates.

### C. On Laptop 3 (Zero-Setup Browser Client)
Open `http://<SCADA_IP>:8080/` in Chrome/Firefox/Edge.

## 3. Instant Fallbacks (If Venue Wi-Fi Blocks LAN Traffic)

- **Fallback 1 (Full 3D SCADA + Deterministic Mock PLC on Laptop 1):**
```bash
python run_demo.py --mode mock --ui scada
```
- **Fallback 2 (All-in-One OpenPLC + Webots + SCADA on Krish's Laptop):**
  Run `python run_demo.py --mode openplc --ui scada` locally on Krish's Windows laptop (no env vars needed), while teammates follow on screen or over LAN browser.
