(**********************************************************************
 ThinkForge - OpenPLC v4 controller
 POU: PROGRAM main

 Frozen interface addresses from config/contract.json:
   Coils 0..3  -> %QX0.0 .. %QX0.3
   Coils 8..10 -> %QX1.0 .. %QX1.2
   HR 1024..1026 -> %MW0 .. %MW2

 SAFETY BEHAVIOUR:
 - E_Stop and Fault_S2 latch the conveyor off and override AI commands.
 - Clear both interlocks, take System_Start low, then deliberately start again.
 - AI setpoints outside 100..600 mm/s are REJECTED, not clipped.
 - The previous safe Active_Speed is retained when a command is rejected.
 - Part_Exit_Pulse is counted on its rising edge only.

 This is a software-in-the-loop demonstration controller, not a certified
 safety PLC. Never connect it to real machinery.
***********************************************************************)

PROGRAM main
VAR
    (* Frozen Modbus coil mapping. *)
    System_Start       AT %QX0.0 : BOOL;   (* Coil 0: HMI -> PLC *)
    Conveyor_Run       AT %QX0.1 : BOOL;   (* Coil 1: PLC -> Simulation *)
    AI_Apply_Cmd       AT %QX0.2 : BOOL;   (* Coil 2: Python -> PLC, auto-reset *)
    AI_Speed_Rejected  AT %QX0.3 : BOOL;   (* Coil 3: PLC -> HMI *)
    E_Stop             AT %QX1.0 : BOOL;   (* Coil 8: HMI/Simulation -> PLC *)
    Fault_S2           AT %QX1.1 : BOOL;   (* Coil 9: HMI/Simulation -> PLC *)
    Part_Exit_Pulse    AT %QX1.2 : BOOL;   (* Coil 10: Simulation -> PLC *)

    (* Frozen Modbus holding-register mapping. *)
    AI_Proposed_Speed   AT %MW0 : INT;     (* HR 1024, mm/s *)
    Active_Speed        AT %MW1 : INT := 350; (* HR 1025, mm/s *)
    Production_Count    AT %MW2 : INT := 0;   (* HR 1026 *)

    (* Internal deterministic state. *)
    Safety_Latched      : BOOL := FALSE;
    Previous_Part_Exit  : BOOL := FALSE;
END_VAR

(* 1. Any active safety interlock latches the machine stopped. *)
IF E_Stop OR Fault_S2 THEN
    Safety_Latched := TRUE;
END_IF;

(* 2. Deliberate reset: both faults must be clear AND Start must be low. *)
IF Safety_Latched AND NOT E_Stop AND NOT Fault_S2 AND NOT System_Start THEN
    Safety_Latched := FALSE;
END_IF;

(* 3. Process an AI proposal. The command coil is auto-reset by the PLC. *)
IF AI_Apply_Cmd THEN
    AI_Apply_Cmd := FALSE;

    IF (AI_Proposed_Speed < 100) OR (AI_Proposed_Speed > 600) THEN
        AI_Speed_Rejected := TRUE;
    ELSIF E_Stop OR Fault_S2 OR Safety_Latched THEN
        (* A safe numerical value is still blocked while an interlock is latched. *)
        AI_Speed_Rejected := TRUE;
    ELSE
        Active_Speed := AI_Proposed_Speed;
        AI_Speed_Rejected := FALSE;
    END_IF;
END_IF;

(* 4. Count completed parts only on a low-to-high edge. *)
IF Part_Exit_Pulse AND NOT Previous_Part_Exit THEN
    IF Production_Count < 32767 THEN
        Production_Count := Production_Count + 1;
    END_IF;
END_IF;
Previous_Part_Exit := Part_Exit_Pulse;

(* 5. Conveyor output is always subordinate to the safety state. *)
IF E_Stop OR Fault_S2 OR Safety_Latched THEN
    Conveyor_Run := FALSE;
ELSE
    Conveyor_Run := System_Start;
END_IF;

END_PROGRAM
