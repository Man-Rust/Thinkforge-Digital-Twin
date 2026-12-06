"""Generate the ThinkForge 12-slide industrial presentation deck (.pptx)."""
from __future__ import annotations

from pathlib import Path
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
OUT_PATH = ROOT / "docs" / "ThinkForge_Final_Presentation.pptx"
ASSETS = ROOT / "docs" / "slides_assets"
PHASE_E = ROOT / "experiments" / "results" / "phase_e_20261206"
RESULTS = ROOT / "results"

# Flat matte dark-graphite industrial palette (matches upgraded SCADA UI)
BG = RGBColor(0x11, 0x13, 0x17)
CARD = RGBColor(0x17, 0x1A, 0x20)
CARD_ALT = RGBColor(0x1E, 0x22, 0x2A)
BORDER = RGBColor(0x2A, 0x30, 0x3B)
TEXT = RGBColor(0xEE, 0xF1, 0xF5)
MUTED = RGBColor(0x93, 0x9B, 0xA8)
BLUE = RGBColor(0x25, 0x63, 0xEB)
BLUE_LIGHT = RGBColor(0x60, 0xA5, 0xFA)
AMBER = RGBColor(0xD9, 0x77, 0x06)
GREEN = RGBColor(0x16, 0xA3, 0x4A)
RED = RGBColor(0xDC, 0x26, 0x26)
FONT = "DejaVu Sans"
MONO = "DejaVu Sans Mono"


def first_existing(*paths: Path) -> Path | None:
    for p in paths:
        if p.is_file():
            return p
    return None


def new_slide(prs: Presentation, slide_num: int, title: str, subtitle: str, notes: str = ""):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background.fill
    bg.solid()
    bg.fore_color.rgb = BG

    # Top accent bar
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.06))
    bar.fill.solid()
    bar.fill.fore_color.rgb = BLUE
    bar.line.fill.background()

    if slide_num > 1:
        tb = slide.shapes.add_textbox(Inches(0.6), Inches(0.28), Inches(11.6), Inches(0.52))
        tf = tb.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = title
        p.font.name = FONT
        p.font.size = Pt(24)
        p.font.bold = True
        p.font.color.rgb = TEXT

        sb = slide.shapes.add_textbox(Inches(0.6), Inches(0.80), Inches(11.6), Inches(0.34))
        stf = sb.text_frame
        stf.word_wrap = True
        sp = stf.paragraphs[0]
        sp.text = subtitle
        sp.font.name = FONT
        sp.font.size = Pt(12.5)
        sp.font.color.rgb = MUTED

        rule = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.6), Inches(1.22), Inches(12.13), Inches(0.02))
        rule.fill.solid()
        rule.fill.fore_color.rgb = BORDER
        rule.line.fill.background()

    # Footer
    ft_l = slide.shapes.add_textbox(Inches(0.6), Inches(7.08), Inches(8.5), Inches(0.3))
    fp = ft_l.text_frame.paragraphs[0]
    fp.text = "THINKFORGE  |  SMART MANUFACTURING DIGITAL TWIN  (main · 5582c2c)"
    fp.font.name = MONO
    fp.font.size = Pt(8.5)
    fp.font.color.rgb = MUTED

    ft_r = slide.shapes.add_textbox(Inches(11.2), Inches(7.08), Inches(1.53), Inches(0.3))
    fr = ft_r.text_frame.paragraphs[0]
    fr.text = f"{slide_num:02d} / 12"
    fr.alignment = PP_ALIGN.RIGHT
    fr.font.name = MONO
    fr.font.size = Pt(8.5)
    fr.font.bold = True
    fr.font.color.rgb = BLUE_LIGHT

    if notes:
        slide.notes_slide.notes_text_frame.text = notes
    return slide


def add_card(slide, left: float, top: float, width: float, height: float, accent: RGBColor | None = None, fill=CARD):
    rect = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    rect.adjustments[0] = 0.03
    rect.fill.solid()
    rect.fill.fore_color.rgb = fill
    rect.line.color.rgb = BORDER
    rect.line.width = Pt(1)
    if accent is not None:
        strip = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(0.055))
        strip.fill.solid()
        strip.fill.fore_color.rgb = accent
        strip.line.fill.background()
    return rect


def add_card_title(slide, left: float, top: float, width: float, text: str, color=BLUE_LIGHT, size=12):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(0.32))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = text
    p.font.name = MONO
    p.font.size = Pt(size)
    p.font.bold = True
    p.font.color.rgb = color
    return tb


def add_bullets(slide, left: float, top: float, width: float, height: float, items: list[tuple[str, str]], font_size=12.5):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    for idx, (lead, body) in enumerate(items):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.space_after = Pt(8)
        p.line_spacing = 1.18
        r1 = p.add_run()
        r1.text = f"▪  {lead}: " if lead else "▪  "
        r1.font.name = FONT
        r1.font.size = Pt(font_size)
        r1.font.bold = True
        r1.font.color.rgb = TEXT

        r2 = p.add_run()
        r2.text = body
        r2.font.name = FONT
        r2.font.size = Pt(font_size)
        r2.font.color.rgb = RGBColor(0xD6, 0xDC, 0xE5)
    return tb


def add_image_or_placeholder(slide, left: float, top: float, width: float, height: float, img_path: Path | None, placeholder_title: str, placeholder_hint: str):
    add_card(slide, left, top, width, height, fill=CARD_ALT)
    pad = 0.14
    box_w = width - 2 * pad
    box_h = height - 2 * pad
    if img_path and img_path.is_file():
        with Image.open(img_path) as im:
            iw, ih = im.size
        img_ratio = iw / max(1, ih)
        box_ratio = box_w / max(0.01, box_h)
        if img_ratio > box_ratio:
            draw_w = box_w
            draw_h = box_w / img_ratio
        else:
            draw_h = box_h
            draw_w = box_h * img_ratio
        dx = left + (width - draw_w) / 2
        dy = top + (height - draw_h) / 2
        slide.shapes.add_picture(str(img_path), Inches(dx), Inches(dy), Inches(draw_w), Inches(draw_h))
    else:
        tb = slide.shapes.add_textbox(Inches(left + 0.3), Inches(top + height / 2 - 0.55), Inches(width - 0.6), Inches(1.1))
        tf = tb.text_frame
        tf.word_wrap = True
        p1 = tf.paragraphs[0]
        p1.text = placeholder_title
        p1.alignment = PP_ALIGN.CENTER
        p1.font.name = MONO
        p1.font.size = Pt(12)
        p1.font.bold = True
        p1.font.color.rgb = BLUE_LIGHT

        p2 = tf.add_paragraph()
        p2.text = placeholder_hint
        p2.alignment = PP_ALIGN.CENTER
        p2.space_before = Pt(6)
        p2.font.name = FONT
        p2.font.size = Pt(10.5)
        p2.font.color.rgb = MUTED


def style_table(table, headers: list[str], rows: list[list[str]], col_widths: list[float], highlight_rows: set[int] | None = None):
    highlight_rows = highlight_rows or set()
    for i, w in enumerate(col_widths):
        table.columns[i].width = Inches(w)

    for c_idx, text in enumerate(headers):
        cell = table.cell(0, c_idx)
        cell.fill.solid()
        cell.fill.fore_color.rgb = CARD_ALT
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = cell.text_frame.paragraphs[0]
        p.text = text
        p.alignment = PP_ALIGN.LEFT if c_idx == 0 else PP_ALIGN.RIGHT
        p.font.name = MONO
        p.font.size = Pt(9.5)
        p.font.bold = True
        p.font.color.rgb = BLUE_LIGHT

    for r_idx, row in enumerate(rows, start=1):
        is_hi = (r_idx - 1) in highlight_rows
        for c_idx, val in enumerate(row):
            cell = table.cell(r_idx, c_idx)
            cell.fill.solid()
            cell.fill.fore_color.rgb = RGBColor(0x1B, 0x24, 0x34) if is_hi else (CARD if r_idx % 2 == 1 else BG)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = cell.text_frame.paragraphs[0]
            p.text = val
            p.alignment = PP_ALIGN.LEFT if c_idx == 0 else PP_ALIGN.RIGHT
            p.font.name = MONO if c_idx > 0 else FONT
            p.font.size = Pt(9.5)
            p.font.bold = is_hi
            p.font.color.rgb = TEXT if is_hi else RGBColor(0xD6, 0xDC, 0xE5)


def build_deck() -> None:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    # ------------------------------------------------------------------
    # SLIDE 1: TITLE & TEAM
    # ------------------------------------------------------------------
    s1 = new_slide(
        prs, 1, "", "",
        notes="Speaker: Manan (30s). Introduce ThinkForge, the 3-person team, and the core thesis: AI optimizes scheduling/energy while deterministic OpenPLC retains 100% safety authority.",
    )
    tag = s1.shapes.add_textbox(Inches(0.75), Inches(0.95), Inches(6.0), Inches(0.35))
    tp = tag.text_frame.paragraphs[0]
    tp.text = "B.TECH ROBOTICS & AUTOMATION  ·  SMART MANUFACTURING"
    tp.font.name = MONO
    tp.font.size = Pt(10.5)
    tp.font.bold = True
    tp.font.color.rgb = BLUE_LIGHT

    h1 = s1.shapes.add_textbox(Inches(0.75), Inches(1.45), Inches(5.8), Inches(1.4))
    h1.text_frame.word_wrap = True
    p = h1.text_frame.paragraphs[0]
    p.text = "ThinkForge"
    p.font.name = FONT
    p.font.size = Pt(46)
    p.font.bold = True
    p.font.color.rgb = TEXT
    p2 = h1.text_frame.add_paragraph()
    p2.text = "Smart Manufacturing Digital Twin"
    p2.font.name = FONT
    p2.font.size = Pt(22)
    p2.font.color.rgb = RGBColor(0xCB, 0xD5, 0xE1)

    sub = s1.shapes.add_textbox(Inches(0.75), Inches(3.15), Inches(5.6), Inches(1.1))
    sub.text_frame.word_wrap = True
    sp = sub.text_frame.paragraphs[0]
    sp.text = "AI-Driven Production Optimization with Deterministic OpenPLC Safety Authority, Industrial SCADA & Dual 3D Visualization."
    sp.font.name = FONT
    sp.font.size = Pt(13.5)
    sp.font.color.rgb = MUTED

    add_card(s1, 0.75, 4.55, 5.55, 1.95, accent=BLUE)
    add_bullets(
        s1, 0.95, 4.78, 5.15, 1.6,
        [
            ("Team", "Manan · Harshdeep · Krish"),
            ("Verified Build", "46/46 unit tests · 25/25 health checks · 0.06% twin error"),
            ("Repository", "github.com/Man-Rust/Thinkforge-Digital-Twin (main)"),
        ],
        font_size=11.5,
    )

    add_image_or_placeholder(
        s1, 6.65, 0.95, 6.05, 5.55,
        first_existing(ASSETS / "scada_3d_hero.png"),
        "[ DROP HERO SCREENSHOT HERE ]",
        "Save your live 3D ROS SCADA screenshot as\ndocs/slides_assets/scada_3d_hero.png and re-run build_presentation.py",
    )

    # ------------------------------------------------------------------
    # SLIDE 2: PROBLEM STATEMENT
    # ------------------------------------------------------------------
    s2 = new_slide(
        prs, 2,
        "Problem Statement",
        "Why smart factories struggle to deploy AI safely on the shop floor",
        notes="Speaker: Manan (45s). Frame the tension between static scheduling waste and the danger of letting AI bypass PLC safety interlocks.",
    )
    add_card(s2, 0.6, 1.48, 5.9, 5.3, accent=RED)
    add_card_title(s2, 0.85, 1.72, 5.4, "THE SHOP-FLOOR CHALLENGE", color=RGBColor(0xF8, 0x71, 0x71))
    add_bullets(
        s2, 0.85, 2.15, 5.4, 4.4,
        [
            ("Static FIFO Waste", "First-in-first-out dispatching builds severe queues at bottleneck stations (1,050.67 s avg wait) and triggers frequent 4.0 s tooling changeovers."),
            ("Energy vs. Throughput", "Fixed conveyor speeds waste power during idle periods and fail to adapt to mixed product loads (Types A, B, C)."),
            ("Safety Trust Gap", "Letting AI models write directly to motors risks overspeeding conveyors or overriding emergency stops."),
            ("Disconnected Silos", "Simulation, PLC control, SCADA dashboards, and 3D views rarely operate on a unified real-time contract."),
        ],
        font_size=12.5,
    )

    add_card(s2, 6.83, 1.48, 5.9, 5.3, accent=GREEN)
    add_card_title(s2, 7.08, 1.72, 5.4, "THE THINKFORGE PRINCIPLE", color=RGBColor(0x4A, 0xDE, 0x80))
    add_bullets(
        s2, 7.08, 2.15, 5.4, 4.4,
        [
            ("AI Proposes, PLC Decides", "Optimizers recommend dispatch order and speed; IEC 61131-3 OpenPLC enforces hard 100–600 mm/s limits and interlocks."),
            ("Zero Python Clamping", "Unsafe 900 mm/s commands travel over Modbus TCP so the PLC itself rejects them and preserves safe active speed."),
            ("Dual-Horizon Twin", "Fast-forward SimPy evaluates 500-part schedules in milliseconds; 20 Hz Live Cell drives live 3D/2D plant state."),
            ("Unified Historian", "Single Modbus poller writes every state, alarm, and AI run to SQLite WAL for auditable traceability."),
        ],
        font_size=12.5,
    )

    # ------------------------------------------------------------------
    # SLIDE 3: OBJECTIVES & SCOPE
    # ------------------------------------------------------------------
    s3 = new_slide(
        prs, 3,
        "Project Objectives & Engineering Scope",
        "Software-in-the-loop industrial automation platform across four integrated pillars",
        notes="Speaker: Manan (45s). Emphasize the 4 pillars and state clearly that this is a software-in-the-loop academic simulation, not certified machinery control.",
    )
    pillars = [
        ("01 · SIMULATE", BLUE, "3-station factory twin (S1 Prep, S2 Bottleneck + 4s changeover, S3 Inspect) with <5% error under noise (achieved 0.06%)."),
        ("02 · OPTIMIZE", AMBER, "Benchmark FIFO, SPT, DEAP Genetic Algorithm, and OR-Tools CP-SAT on 500 seeded multi-product orders."),
        ("03 · PROTECT", RED, "OpenPLC Runtime v4.4.0 owns Conveyor_Run, Active_Speed (100–600 mm/s), AI_Speed_Rejected, E-Stop, and Fault_S2."),
        ("04 · VISUALIZE", GREEN, "Zero-build ISA-101 SCADA + offline Three.js 3D ROS Twin + redesigned Webots 3D plant synced over private LAN."),
    ]
    for idx, (heading, col, desc) in enumerate(pillars):
        x = 0.6 + idx * 3.1
        add_card(s3, x, 1.55, 2.88, 3.65, accent=col)
        add_card_title(s3, x + 0.2, 1.82, 2.48, heading, color=col, size=11.5)
        tb = s3.shapes.add_textbox(Inches(x + 0.2), Inches(2.28), Inches(2.48), Inches(2.7))
        tb.text_frame.word_wrap = True
        p = tb.text_frame.paragraphs[0]
        p.text = desc
        p.line_spacing = 1.25
        p.font.name = FONT
        p.font.size = Pt(12)
        p.font.color.rgb = RGBColor(0xD6, 0xDC, 0xE5)

    add_card(s3, 0.6, 5.45, 12.13, 1.32, accent=BORDER, fill=CARD_ALT)
    add_bullets(
        s3, 0.85, 5.63, 11.6, 1.0,
        [
            ("Scope & Honesty Boundary", "ThinkForge is a software-in-the-loop academic digital twin running OpenPLC Runtime v4.4.0 in Docker and deterministic SimPy/LiveCell models — not SIL-certified physical machinery control."),
            ("Reproducibility", "All 500 orders (data/order_500.csv, seed=42), frozen Modbus maps (config/contract.json), and Phase E artifacts are version-controlled on GitHub."),
        ],
        font_size=11,
    )

    # ------------------------------------------------------------------
    # SLIDE 4: SYSTEM ARCHITECTURE (3-LAPTOP LAN)
    # ------------------------------------------------------------------
    s4 = new_slide(
        prs, 4,
        "System Architecture & Multi-Laptop LAN Deployment",
        "One factory, three workstations, single serialized Modbus poller, zero shared-file locks",
        notes="Speaker: Harshdeep (60s). Explain the single-poller rule, why SQLite is never shared over a network folder, and how server-side freshness protects Webots from clock skew.",
    )
    nodes = [
        ("WORKSTATION 1 · SCADA & AI HOST (LINUX)", BLUE, [
            ("Runtime", "Starlette + Uvicorn (:8080), single 250 ms Modbus poller."),
            ("Engines", "Batch SimPy, DEAP GA, OR-Tools, 20 Hz Live Cell."),
            ("Storage", "Authoritative SQLite WAL historian (data/thinkforge.db)."),
            ("UI", "Solid matte SCADA + offline 3D ROS WebGL Twin."),
        ]),
        ("WORKSTATION 2 · PLC & WEBOTS (KRISH · WIN 11)", AMBER, [
            ("PLC Runtime", "Docker OpenPLC v4.4.0 running plc/main_plc.st."),
            ("Modbus TCP", "Port 1502 -> container 502 (private LAN firewall rule)."),
            ("3D Mirror", "Webots R2025a (thinkforge_factory.wbt)."),
            ("LAN Adapter", "Read-only GET /api/telemetry/latest w/ server freshness."),
        ]),
        ("WORKSTATION 3 · HISTORIAN CLIENT (HARSHDEEP)", GREEN, [
            ("Zero Setup", "Opens http://<SCADA_IP>:8080/ in standard browser."),
            ("Live Stream", "10 Hz /ws/live WebSocket telemetry & alarm log."),
            ("Audit Role", "Presents Modbus map, speed chart & Exp 4 proof."),
            ("Fallback", "Full single-laptop --mode mock works offline anytime."),
        ]),
    ]
    for idx, (title_txt, col, bullets) in enumerate(nodes):
        x = 0.6 + idx * 4.13
        add_card(s4, x, 1.5, 3.87, 4.1, accent=col)
        add_card_title(s4, x + 0.18, 1.72, 3.5, title_txt, color=col, size=10)
        add_bullets(s4, x + 0.18, 2.15, 3.5, 3.3, bullets, font_size=11)

    add_card(s4, 0.6, 5.8, 12.13, 0.98, accent=BLUE, fill=CARD_ALT)
    flow = s4.shapes.add_textbox(Inches(0.8), Inches(6.05), Inches(11.73), Inches(0.5))
    fp = flow.text_frame.paragraphs[0]
    fp.text = "DATA FLOW:   AI Optimizers  ->  SCADA Gateway (Single Poller + SQLite WAL)  <--Modbus :1502-->  OpenPLC v4.4.0   |   SCADA  --WS 10Hz-->  3D Browsers   &   --HTTP GET-->  Webots"
    fp.alignment = PP_ALIGN.CENTER
    fp.font.name = MONO
    fp.font.size = Pt(9.8)
    fp.font.bold = True
    fp.font.color.rgb = TEXT

    # ------------------------------------------------------------------
    # SLIDE 5: SIMPY + LIVE CELL DUAL SIMULATION
    # ------------------------------------------------------------------
    s5 = new_slide(
        prs, 5,
        "Dual Simulation: Batch SimPy vs. 20 Hz Live Cell",
        "Fast-forward analytical evaluation paired with PLC-paced real-time cell execution",
        notes="Speaker: Manan (60s). Clarify why ThinkForge preserves both sim/factory.py (fast batch evaluation for optimizers) and sim/live_cell.py (real-time visual cell frozen by PLC faults).",
    )
    add_card(s5, 0.6, 1.48, 5.7, 5.3, accent=BLUE)
    add_card_title(s5, 0.85, 1.7, 5.2, "THREE-STATION CELL MODEL", color=BLUE_LIGHT)
    add_bullets(
        s5, 0.85, 2.12, 5.2, 4.5,
        [
            ("Station 1 (Prep)", "Pneumatic clamping & deburring — A: 6 s · B: 8 s · C: 5 s."),
            ("Station 2 (Bottleneck CNC)", "Machining center — A: 14 s · B: 18 s · C: 11 s + 4.0 s tooling changeover on product type switch."),
            ("Station 3 (Inspect & Sort)", "Vision scan & diverter — A: 5 s · B: 6 s · C: 4 s into Bins A, B, C."),
            ("Transfers & Dataset", "Two 2.0 m conveyor belts; 500 seeded parts (data/order_500.csv, seed=42)."),
            ("Batch vs. Live Split", "sim/factory.py scores full 500-part schedules for AI; sim/live_cell.py steps at 20 Hz strictly under PLC Conveyor_Run & Active_Speed."),
        ],
        font_size=11.5,
    )

    add_image_or_placeholder(
        s5, 6.55, 1.48, 6.18, 5.3,
        first_existing(ASSETS / "scada_2d_schematic.png", PHASE_E / "thinkforge_factory_1.png"),
        "[ 2D SCHEMATIC / LIVE CELL SNAPSHOT ]",
        "Drop a screenshot of the 2D SCHEMATIC toggle as\ndocs/slides_assets/scada_2d_schematic.png",
    )

    # ------------------------------------------------------------------
    # SLIDE 6: AI SCHEDULING & OPTIMIZATION
    # ------------------------------------------------------------------
    s6 = new_slide(
        prs, 6,
        "AI Production Scheduling & Speed Optimization",
        "Comparing baseline heuristics, DEAP Genetic Algorithm, and OR-Tools CP-SAT",
        notes="Speaker: Manan (60s). Explain how DEAP GA clusters product families to cut S2 4-second changeovers and tunes conveyor speed to save >20% energy per part.",
    )
    add_card(s6, 0.6, 1.48, 5.55, 5.3, accent=AMBER)
    add_card_title(s6, 0.85, 1.7, 5.05, "FOUR BENCHMARKED STRATEGIES", color=AMBER)
    add_bullets(
        s6, 0.85, 2.12, 5.05, 4.5,
        [
            ("FIFO (Baseline)", "Arrival-order dispatch at fixed 350 mm/s — frequent S2 changeovers and 1,050.67 s average queue wait."),
            ("SPT (Heuristic)", "Shortest Processing Time first — maximizes raw throughput (250.59 pph) but leaves heavy tail wait (710.53 s)."),
            ("DEAP Genetic Algorithm", "Pop 28, 30 gens — jointly evolves part sequence & safe speed. Cuts avg wait 98.2% (to 18.86 s) and energy/part 20.39%."),
            ("OR-Tools CP-SAT", "5 s constraint-programming solver — achieves lowest energy per part (20.05 Wh, -20.63% vs. FIFO) with +15.37% throughput."),
        ],
        font_size=11.8,
    )

    add_image_or_placeholder(
        s6, 6.4, 1.48, 6.33, 5.3,
        first_existing(PHASE_E / "ga_convergence.png", RESULTS / "plot_ga_convergence.png"),
        "[ GA CONVERGENCE PLOT ]",
        "Expected at experiments/results/phase_e_20261206/ga_convergence.png",
    )

    # ------------------------------------------------------------------
    # SLIDE 7: OPENPLC & FROZEN MODBUS CONTRACT
    # ------------------------------------------------------------------
    s7 = new_slide(
        prs, 7,
        "OpenPLC Runtime v4 & Deterministic Safety Interlocks",
        "Frozen Modbus TCP contract (config/contract.json) — sole authority over actuator outputs",
        notes="Speaker: Krish (75s). Walk through the Modbus coil/register map, Structured Text bounds check (100-600 mm/s), and why clearing Fault_S2 or E_Stop never auto-restarts the line.",
    )
    add_card(s7, 0.6, 1.48, 5.75, 5.3, accent=RED)
    add_card_title(s7, 0.85, 1.7, 5.25, "DETERMINISTIC PLC SAFETY RULES (plc/main_plc.st)", color=RGBColor(0xF8, 0x71, 0x71))
    add_bullets(
        s7, 0.85, 2.12, 5.25, 4.5,
        [
            ("Sole Output Authority", "Python/AI can never write Conveyor_Run, Active_Speed, AI_Speed_Rejected, or Production_Count directly."),
            ("Strict Speed Bounds", "Allowed range 100–600 mm/s. Unsafe 900 mm/s proposal reaches PLC, sets AI_Speed_Rejected=TRUE, and retains last safe speed."),
            ("Hard Interlock Priority", "E_Stop (Coil 8) and Fault_S2 (Coil 9) override System_Start immediately and halt the belt."),
            ("Safe Manual Recovery", "Clearing E_Stop or Fault_S2 keeps Conveyor_Run=0 until System_Start cycles low and a fresh manual Start arrives."),
            ("Rising-Edge Counting", "Production_Count increments strictly on rising edges of Part_Exit_Pulse (Coil 10)."),
        ],
        font_size=11.5,
    )

    add_card(s7, 6.58, 1.48, 6.15, 5.3, accent=BLUE)
    add_card_title(s7, 6.82, 1.7, 5.7, "FROZEN MODBUS TCP CONTRACT (DEFAULT 127.0.0.1:1502)", color=BLUE_LIGHT, size=10.5)
    tbl_shape = s7.shapes.add_table(11, 4, Inches(6.8), Inches(2.12), Inches(5.72), Inches(4.42))
    style_table(
        tbl_shape.table,
        ["Signal", "Type", "Addr", "Owner"],
        [
            ["System_Start", "Coil", "0", "SCADA / Op"],
            ["Conveyor_Run", "Coil", "1", "PLC Output"],
            ["AI_Apply_Cmd", "Coil", "2", "AI / SCADA"],
            ["AI_Speed_Rejected", "Coil", "3", "PLC Output"],
            ["E_Stop", "Coil", "8", "Safety Input"],
            ["Fault_S2", "Coil", "9", "Fault Input"],
            ["Part_Exit_Pulse", "Coil", "10", "Cell Pulse"],
            ["AI_Proposed_Speed", "HR", "1024", "AI / SCADA"],
            ["Active_Speed", "HR", "1025", "PLC Output"],
            ["Production_Count", "HR", "1026", "PLC Output"],
        ],
        [2.25, 0.85, 0.82, 1.80],
        highlight_rows={1, 3, 8, 9},
    )

    # ------------------------------------------------------------------
    # SLIDE 8: INDUSTRIAL SCADA & 3D ROS TWIN
    # ------------------------------------------------------------------
    s8 = new_slide(
        prs, 8,
        "Industrial SCADA & Offline 3D ROS-Style Digital Twin",
        "Flat matte dark-graphite control room with vendored Three.js synced 1:1 to Live Cell",
        notes="Speaker: Harshdeep (60s). Highlight zero-build Starlette/Uvicorn stack, 10 Hz WebSocket frames, SQLite WAL event logging, and clickable 3D stations.",
    )
    add_card(s8, 0.6, 1.48, 5.45, 5.3, accent=BLUE)
    add_card_title(s8, 0.85, 1.7, 4.95, "SCADA & 3D WORKSPACE FEATURES", color=BLUE_LIGHT)
    add_bullets(
        s8, 0.85, 2.12, 4.95, 4.5,
        [
            ("Zero-Build Web Stack", "Starlette + Uvicorn (:8080), 10 Hz /ws/live WebSocket, offline vendored Three.js (~1.3 MB, no npm/internet needed)."),
            ("Industrial 3D Mechanics", "4 motorized belt segments, machined A/B/C workpieces, S1 clamps, S2 CNC spindle + 4.0 s rotating ATC turret + fault halo, S3 vision laser + Bins A/B/C."),
            ("ROS Engineering HUD", "Toggleable TF coordinate frames (base_link, s1/s2/s3), 6 camera presets (ISO/S1/S2/S3/SORT/TOP), clickable station inspector."),
            ("SQLite WAL Historian", "Live Proposed vs. Active Speed plot, searchable event log, and automatic stale-telemetry freeze protection."),
        ],
        font_size=11.5,
    )

    add_image_or_placeholder(
        s8, 6.28, 1.48, 6.45, 5.3,
        first_existing(ASSETS / "scada_3d_inspector.png", ASSETS / "scada_3d_hero.png"),
        "[ 3D ROS TWIN + STATION INSPECTOR ]",
        "Drop a close-up screenshot of S2 CNC / Inspector HUD as\ndocs/slides_assets/scada_3d_inspector.png",
    )

    # ------------------------------------------------------------------
    # SLIDE 9: WEBOTS 3D PLANT MIRROR
    # ------------------------------------------------------------------
    s9 = new_slide(
        prs, 9,
        "Webots R2025a Secondary 3D Plant Mirror",
        "Overhauled industrial factory world with dual local SQLite & remote LAN telemetry",
        notes="Speaker: Krish (60s). Show the industrial visual overhaul and explicitly note the honest engineering boundary: Webots mirrors PLC telemetry, not individual LiveCell coordinates.",
    )
    add_card(s9, 0.6, 1.48, 5.45, 5.3, accent=GREEN)
    add_card_title(s9, 0.85, 1.7, 4.95, "INDUSTRIAL OVERHAUL & LAN SYNC", color=RGBColor(0x4A, 0xDE, 0x80))
    add_bullets(
        s9, 0.85, 2.12, 4.95, 4.5,
        [
            ("Redesigned World (.wbt)", "Matte off-white/steel S1–S3 cabinets, CNC viewport, brushed conveyor guide rails, 18 speed-synced rollers, Andon towers, machined A/B/C parts, 3 bins."),
            ("Dual Telemetry Mode", "Defaults to local SQLite WAL; sets THINKFORGE_SCADA_URL in LAN mode to poll read-only GET /api/telemetry/latest."),
            ("Fail-Closed Safety", "Uses server-side telemetry_fresh (eliminating Linux/Windows clock skew) and halts animation on PLC disconnect or invalid speed."),
            ("Honest Scope Limit", "Animates three representative products synced to authoritative PLC speed, faults, and diverter pulses — not 1:1 LiveCell part coordinates."),
        ],
        font_size=11.5,
    )

    add_image_or_placeholder(
        s9, 6.28, 1.48, 6.45, 5.3,
        first_existing(ASSETS / "webots_upgraded.png", PHASE_E / "webots_mock_shared_running_20261206.png"),
        "[ WEBOTS 3D PLANT SCREENSHOT ]",
        "Drop a fresh screenshot from Krish's laptop as\ndocs/slides_assets/webots_upgraded.png (currently using verified Phase E capture)",
    )

    # ------------------------------------------------------------------
    # SLIDE 10: VERIFIED PHASE E BENCHMARKS
    # ------------------------------------------------------------------
    s10 = new_slide(
        prs, 10,
        "Experimental Comparison & Verified Phase E KPIs",
        "Deterministic SimPy benchmarks (500 orders · data/order_500.csv · seed=42)",
        notes="Speaker: Manan (75s). Point out that while SPT edges out raw throughput slightly, DEAP GA cuts waiting time by 98.2% (1050.67s -> 18.86s) and energy/part by 20.39%, holding strong under the 600s S2 breakdown.",
    )
    tbl10 = s10.shapes.add_table(9, 7, Inches(0.6), Inches(1.42), Inches(12.13), Inches(2.85))
    style_table(
        tbl10.table,
        ["Scenario · Strategy", "Throughput", "vs FIFO", "Makespan", "Avg Wait", "Energy/Part", "Energy Δ"],
        [
            ["Normal · FIFO Baseline", "211.44 pph", "0.00%", "8513.14 s", "1050.67 s", "25.26 Wh", "0.00%"],
            ["Normal · SPT Heuristic", "250.59 pph", "+18.52%", "7183.14 s", "710.53 s", "21.93 Wh", "-13.18%"],
            ["Normal · DEAP GA", "248.18 pph", "+17.38%", "7252.78 s", "18.86 s", "20.11 Wh", "-20.39%"],
            ["Normal · OR-Tools CP-SAT", "243.94 pph", "+15.37%", "7379.00 s", "192.09 s", "20.05 Wh", "-20.63%"],
            ["S2 Fault · FIFO Baseline", "197.70 pph", "0.00%", "9104.71 s", "1201.32 s", "25.58 Wh", "0.00%"],
            ["S2 Fault · SPT Heuristic", "231.37 pph", "+17.03%", "7779.71 s", "839.78 s", "22.26 Wh", "-12.98%"],
            ["S2 Fault · DEAP GA", "229.40 pph", "+16.03%", "7846.53 s", "91.39 s", "20.41 Wh", "-20.21%"],
            ["S2 Fault · OR-Tools CP-SAT", "225.82 pph", "+14.22%", "7971.00 s", "326.28 s", "20.38 Wh", "-20.33%"],
        ],
        [3.15, 1.55, 1.25, 1.55, 1.55, 1.63, 1.45],
        highlight_rows={2, 3, 6, 7},
    )

    add_image_or_placeholder(
        s10, 0.6, 4.42, 7.65, 2.5,
        first_existing(PHASE_E / "comparison_kpis.png", RESULTS / "plot_solver_benchmark.png"),
        "[ PHASE E KPI COMPARISON PLOT ]",
        "Expected at experiments/results/phase_e_20261206/comparison_kpis.png",
    )
    add_card(s10, 8.45, 4.42, 4.28, 2.5, accent=GREEN)
    add_card_title(s10, 8.68, 4.62, 3.85, "KEY MEASURED GAINS", color=RGBColor(0x4A, 0xDE, 0x80))
    add_bullets(
        s10, 8.68, 5.0, 3.85, 1.85,
        [
            ("-98.2% Wait Time", "DEAP GA drops avg wait from 1050.67 s to 18.86 s."),
            ("-20.6% Energy/Part", "OR-Tools hits 20.05 Wh/part; DEAP GA hits 20.11 Wh."),
            ("Fault Resilience", "DEAP GA retains +16.03% throughput during a 600 s S2 fault."),
        ],
        font_size=10.5,
    )

    # ------------------------------------------------------------------
    # SLIDE 11: SAFETY PROOF & VERIFICATION EVIDENCE
    # ------------------------------------------------------------------
    s11 = new_slide(
        prs, 11,
        "Safety Proof & Automated Integration Verification",
        "Strict separation between live OpenPLC Runtime proof and offline Mock PLC evidence",
        notes="Speaker: Krish & Harshdeep (60s). Krish explains the 6/6 OpenPLC Runtime safety proof; Harshdeep covers the 46/46 unit tests, 25/25 health checks, and 0.06% twin validation error.",
    )
    kpis = [
        ("46 / 46", "AUTOMATED UNIT TESTS", GREEN),
        ("25 / 25", "HEALTH CHECKS (0 FAIL)", BLUE),
        ("6 / 6", "LIVE OPENPLC SAFETY PROOF", AMBER),
        ("0.06%", "TWIN VALIDATION ERROR (<5%)", GREEN),
    ]
    for idx, (val, lbl, col) in enumerate(kpis):
        x = 0.6 + idx * 3.1
        add_card(s11, x, 1.45, 2.88, 1.25, accent=col)
        vb = s11.shapes.add_textbox(Inches(x + 0.15), Inches(1.62), Inches(2.58), Inches(0.55))
        vp = vb.text_frame.paragraphs[0]
        vp.text = val
        vp.alignment = PP_ALIGN.CENTER
        vp.font.name = MONO
        vp.font.size = Pt(24)
        vp.font.bold = True
        vp.font.color.rgb = TEXT

        lb = s11.shapes.add_textbox(Inches(x + 0.15), Inches(2.22), Inches(2.58), Inches(0.35))
        lp = lb.text_frame.paragraphs[0]
        lp.text = lbl
        lp.alignment = PP_ALIGN.CENTER
        lp.font.name = MONO
        lp.font.size = Pt(8.8)
        lp.font.color.rgb = MUTED

    add_card(s11, 0.6, 2.92, 5.85, 3.92, accent=AMBER)
    add_card_title(s11, 0.85, 3.14, 5.35, "6-STEP OPENPLC SAFETY SEQUENCE (VERIFIED)", color=AMBER)
    add_bullets(
        s11, 0.85, 3.55, 5.35, 3.15,
        [
            ("1–2. Start & Safe Speed", "System_Start=1 enables conveyor; 250 mm/s proposal accepted."),
            ("3. Unsafe Rejection", "900 mm/s reaches OpenPLC -> AI_Speed_Rejected=1, Active_Speed stays 250 mm/s."),
            ("4–5. Fault_S2 & Recovery", "Fault halts belt immediately; clearing fault holds belt stopped until manual restart."),
            ("6. Emergency Stop", "E_Stop halts conveyor; clearing E_Stop never auto-restarts production."),
            ("Evidence Artifacts", "exp06_openplc_safety_post_socket_reuse.json kept separate from exp06_mock_plc_safety.json."),
        ],
        font_size=10.8,
    )

    add_image_or_placeholder(
        s11, 6.68, 2.92, 6.05, 3.92,
        first_existing(RESULTS / "plot_exp4_safety_recovery.png", RESULTS / "plot_twin_validation.png"),
        "[ SAFETY RECOVERY / TWIN VALIDATION PLOT ]",
        "Expected at results/plot_exp4_safety_recovery.png",
    )

    # ------------------------------------------------------------------
    # SLIDE 12: CONCLUSION, LIMITATIONS & FUTURE WORK
    # ------------------------------------------------------------------
    s12 = new_slide(
        prs, 12,
        "Conclusion, Limitations & Future Work",
        "Safe AI-assisted smart manufacturing verified end-to-end",
        notes="Speaker: Manan (45s). Summarize the engineering takeaway, acknowledge limitations candidly, and transition smoothly into the live 3-laptop demonstration.",
    )
    add_card(s12, 0.6, 1.48, 3.87, 4.15, accent=GREEN)
    add_card_title(s12, 0.82, 1.72, 3.45, "KEY ACHIEVEMENTS", color=RGBColor(0x4A, 0xDE, 0x80))
    add_bullets(
        s12, 0.82, 2.15, 3.45, 3.3,
        [
            ("Efficiency", "+17.38% throughput & -20.39% energy/part (DEAP GA) with -98.2% wait time."),
            ("Safety", "100% deterministic OpenPLC safety enforcement (6/6 live proof)."),
            ("Integration", "Offline 3D ROS SCADA + upgraded Webots + multi-laptop LAN mode."),
        ],
        font_size=11.5,
    )

    add_card(s12, 4.73, 1.48, 3.87, 4.15, accent=AMBER)
    add_card_title(s12, 4.95, 1.72, 3.45, "HONEST LIMITATIONS", color=AMBER)
    add_bullets(
        s12, 4.95, 2.15, 3.45, 3.3,
        [
            ("SIL Scope", "Software-in-the-loop academic simulation, not certified industrial hardware control."),
            ("Single Seed", "Phase E KPIs reflect fixed seed=42 runs; multi-seed CIs are future work."),
            ("Webots Scope", "Mirrors authoritative PLC telemetry rather than individual LiveCell part coordinates."),
        ],
        font_size=11.5,
    )

    add_card(s12, 8.86, 1.48, 3.87, 4.15, accent=BLUE)
    add_card_title(s12, 9.08, 1.72, 3.45, "FUTURE ROADMAP", color=BLUE_LIGHT)
    add_bullets(
        s12, 9.08, 2.15, 3.45, 3.3,
        [
            ("Hardware PLC", "Deploy ST logic on Siemens S7-1200 / Raspberry Pi via OPC UA."),
            ("Predictive Maintenance", "Integrate S2 spindle vibration & anomaly detection into SCADA."),
            ("Per-Part 3D Sync", "Stream individual LiveCell coordinates into Webots & multi-seed sweeps."),
        ],
        font_size=11.5,
    )

    add_card(s12, 0.6, 5.85, 12.13, 0.95, accent=BLUE, fill=CARD_ALT)
    cta = s12.shapes.add_textbox(Inches(0.8), Inches(6.08), Inches(11.73), Inches(0.5))
    cp = cta.text_frame.paragraphs[0]
    cp.text = "LIVE 3-LAPTOP DEMONSTRATION NEXT   ·   github.com/Man-Rust/Thinkforge-Digital-Twin"
    cp.alignment = PP_ALIGN.CENTER
    cp.font.name = MONO
    cp.font.size = Pt(12)
    cp.font.bold = True
    cp.font.color.rgb = TEXT

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(OUT_PATH))
    print(f"[PASS] Generated 12-slide presentation: {OUT_PATH} ({OUT_PATH.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    build_deck()
