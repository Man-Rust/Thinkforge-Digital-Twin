# ThinkForge Viva Questions and Answers

### 1. What problem does ThinkForge address?

It demonstrates how a manufacturing-cell digital twin, a PLC, an optimizer and
an operator dashboard can share live state and safe command boundaries.

### 2. What is the difference between the batch model and the live cell?

`sim/factory.py` fast-forwards an entire order to compare KPIs. The separate
`sim/live_cell.py` advances a deterministic cell in real time, with visible
queues, parts, changeovers and live metrics.

### 3. Why keep two simulation models?

The batch model supports repeatable scheduling comparisons. The live cell
supports operator interaction and integration timing. Keeping them separate
preserves the existing optimizer API and avoids treating a live animation as a
batch KPI run.

### 4. How does PLC communication work?

The Python bridge uses Modbus TCP with the frozen coils and holding registers
from `config/contract.json`. SCADA serializes its reads and writes through one
PLC bridge instance.

### 5. Why does the speed command write the register before a coil?

The bridge writes `AI_Proposed_Speed` at holding register 1024, then raises
`AI_Apply_Cmd` coil 2. This lets the PLC read a complete proposal when it scans
the command.

### 6. What happens for 900 mm/s?

The PLC rejects it, sets its rejection indicator and keeps the previous
`Active_Speed`. The value is not clipped to 600 mm/s.

### 7. How do E-stop and Station 2 fault recovery work?

Either input latches the conveyor off. Clear the fault, hold `System_Start` low
for at least a PLC scan to reset the latch, then intentionally request Start.
Clearing a fault does not restart the line.

### 8. Is the software E-stop safety-rated?

No. It proves software control behavior only. The project is not a certified
safety PLC and must not control real machinery.

### 9. Where does AI fit in the control architecture?

The optimizer is supervisory. It proposes sequence and speed settings. The PLC
remains the safety authority and can reject the command.

### 10. What objective do the optimizers compare?

They use the repository's normalized objective and evaluate throughput,
waiting time, makespan, utilization, downtime and energy-related model outputs.
The exact scoring implementation remains in the existing optimizer modules.

### 11. What does the S2 breakdown experiment represent?

It injects an S2 fault window from 2000 to 2600 simulated seconds in the batch
model. It is a simulation scenario, not an observed machine failure.

### 12. What were the Phase E optimizer results?

On one fixed 500-part order and seed 42, SPT reached 250.59 parts/h,
GA reached 248.18 parts/h, and OR-Tools reached 243.94 parts/h versus a FIFO
baseline of 211.44 parts/h. GA had the lowest average wait among those three;
OR-Tools had the lowest energy per part. These are single-run simulator
outputs, not production improvements.

### 13. How does the historian work?

SQLite WAL stores telemetry, state-transition events and optimizer runs. SCADA
writes telemetry every 250 ms; dashboards read a recent window and events.

### 14. How does Webots use the historian?

The Supervisor reads the latest telemetry row and mirrors conveyor state,
speed, faults, rejection and production count. It animates representative
products rather than each `LiveCellSimulator` part coordinate.

### 15. Why did the Phase E demo use port 21503 for OpenPLC?

Port 1502 was already occupied by an existing Mock PLC process. The OpenPLC
runtime ran inside Docker without a host mapping, so a temporary loopback-only
forwarder exposed its Modbus port at 21503. The frozen Modbus contract was not
changed.

### 16. How do you distinguish Mock from OpenPLC evidence?

The health route reports `backend_mode`. The Mock proof manifest says `mock`
and `openplc_verified=false`. Actual OpenPLC evidence was collected only after
health reported `backend_mode=openplc` and a live connected runtime.

### 17. How was shared historian integration checked?

The Webots overlay showed 240 mm/s and output 87, matching the newest row in
the isolated Mock historian. The repository-default database showed different
values. The controller log prints the default path literally, so the visible
count and selected DB row were compared directly.

### 18. What is a current integration limitation?

The Webots animation is representative and cannot show every live-cell queue
position because individual part coordinates are not stored in the shared
historian. Its startup log also needs to display the resolved DB path instead
of the repository default literal.

### 19. Why did the Modbus client change to keep a TCP connection open?

At 250 ms polling, closing a socket for every coil/register created thousands
of Windows `TIME_WAIT` connections and eventually prevented new connections.
The client now reuses one connection; safety rules and Modbus addresses are
unchanged.

### 20. What remains outside the verification claim?

The results do not certify the PLC, prove production throughput, validate a
real factory installation or represent individual Webots part-level
synchronization. They validate the software-in-the-loop demonstration paths.
