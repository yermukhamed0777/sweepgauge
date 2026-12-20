"""Build the A4 apparatus. Only this script needs ReportLab."""

from math import cos, radians, sin
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

ink = "#132c40"
green = "#006b63"
grey = "#53697a"
light = "#abbac4"
red = "#ae4231"
pdf = canvas.Canvas(str(Path(__file__).with_name("Print-K14.pdf")), pagesize=landscape(A4), invariant=True)
pdf.setTitle("SweepGauge / K14 passive motion bench")


def text(x, y, s, size=9, c=ink, b=False, align="left"):
    pdf.setFont("Helvetica-Bold" if b else "Helvetica", size)
    pdf.setFillColor(HexColor(c))
    getattr(pdf, {"left": "drawString", "center": "drawCentredString", "right": "drawRightString"}[align])(
        x * mm, y * mm, str(s)
    )


def line(x, y, X, Y, c=ink, w=0.35):
    pdf.setStrokeColor(HexColor(c))
    pdf.setLineWidth(w * mm)
    pdf.line(x * mm, y * mm, X * mm, Y * mm)


def rect(x, y, a, b, c=ink):
    pdf.setStrokeColor(HexColor(c))
    pdf.setLineWidth(0.2 * mm)
    pdf.rect(x * mm, y * mm, a * mm, b * mm)


def ring(x, y, r, c=grey, w=0.18):
    pdf.setStrokeColor(HexColor(c))
    pdf.setLineWidth(w * mm)
    pdf.circle(x * mm, y * mm, r * mm)


def target(x, y, key):
    for r in [9, 10, 11, 12, 13, 14, 15]:
        ring(x, y, r, green if r == 12 else light, 0.3 if r == 12 else 0.14)
    line(x - 18, y, x + 18, y, green, 0.18)
    line(x, y - 18, x, y + 18, green, 0.18)
    text(x, y + 20, key, 11, green, True, "center")


def bar(x, y, vertical=False):
    a, b = (0, 1) if vertical else (1, 0)
    line(x, y, x + a * 100, y + b * 100)
    for i in range(0, 101, 10):
        t = 2 if i in (0, 100) else 1
        line(x + a * i - b * t, y + b * i - a * t, x + a * i + b * t, y + b * i + a * t)
    pdf.saveState()
    pdf.translate(x * mm, y * mm)
    pdf.rotate(90 if vertical else 0)
    text(50, 2.8, "100 mm", 8, grey, True, "center")
    pdf.restoreState()


def header(n, title):
    text(12, 193, "K / 14", 14, green, True)
    text(34, 193, title, 14, ink, True)
    text(285, 194, f"SWEEPGAUGE     /     BENCH STUDY      {n}   /   3", 9, grey, True, "right")
    line(12, 189, 285, 189, light, 0.24)


def lines(x, y, items, dy=5):
    for i, s in enumerate(items):
        text(x, y - i * dy, s, 9, grey)


# 1: pivot 76,105. Arc labels outside the 110 mm arm.
text(12, 194, "K / 14     Pivot board", 14, green, True)
text(285, 194, "01   /   03", 10, grey, True, "right")
text(12, 181, "A4 landscape", 10, ink, True)
lines(12, 174, ["Print at 100%.", "Disable fitting.", "Check both bars.", "Tape flat to card."])
bar(19, 43, True)
bar(27, 14)
x, y = 76, 105
for i in range(-45, 46):
    t = radians(i)
    length = 7 if i % 5 == 0 else 3.5

    def point(r, theta=t):
        return x + r * cos(theta), y + r * sin(theta)

    line(*point(111), *point(111 + length), ink if i % 5 == 0 else grey, 0.32 if i % 5 == 0 else 0.17)
    if i % 5 == 0:
        X, Y = point(124)
        text(X, Y - 1.1, f"{i:+d}" if i else "0", 8, ink, True, "center")
    if i in (-45, 0, 45):
        line(x, y, *point(110), light, 0.18)
ring(x, y, 1.5, ink)
line(x - 4, y, x + 4, y)
line(x, y - 4, x, y + 4)
text(72, 96, "P", 11, ink, True)
target(146, 105, "A")
target(221, 105, "B")
text(110, 156, "+45°", 10, green, True)
text(110, 52, "-45°", 10, green, True)
text(213, 173, "01   /   Control at B", 11, green, True)
lines(213, 166, ["Place the stop at B only.", "Sweep the arm both ways.", "Note any rubbing or obstruction."])
text(213, 65, "02   /   Contact at A", 11, green, True)
lines(
    213,
    58,
    [
        "Move the same stop to A only.",
        "Start at -45° and turn toward zero.",
        "Read the center pointer from above.",
        "Stop at first touch. Swing around",
        "the clear side to +45°. Repeat",
        "from that side toward zero.",
        "Do not push through the stop.",
    ],
)
text(12, 25, "Pivot to A    70 mm      /      Pivot to B    145 mm", 9, ink, True)
text(210, 12, "1° per tick    /    counterclockwise positive", 8, grey)
pdf.showPage()

header(2, "Strip and linear track")
text(16, 178, "Cut around the solid outline", 11, green, True)
text(159, 178, "122 x 20 mm     /     pivot to tip 110 mm", 9, grey)
# Strip lower left = 35,147
rect(35, 147, 122, 20)
line(35, 157, 157, 157, green, 0.25)
ring(47, 157, 1.5, grey)
line(47, 153, 47, 161)
line(153, 159, 157, 157, green, 0.45)
line(153, 155, 157, 157, green, 0.45)
text(44, 162, "P", 8, ink, True)
text(72, 160, "SWEEPGAUGE    /    K14", 9, ink, True)
text(75, 150, "Keep both long edges straight.", 8, grey)
lines(
    169,
    163,
    [
        "Glue this strip to stiff, flat card.",
        "Cut before making the pivot hole.",
        "Use the slide track first, then pin",
        "the strip on sheet 1.",
    ],
)
line(14, 139, 256, 139, light, 0.2)
text(16, 129, "Linear slide     /     fixed stop at C", 12, green, True)
lines(
    16,
    121,
    [
        "At zero align the rear edge with the tall 0 mark. Slide to the right along a straight guide.",
        "Read the rear edge at first touch. Lift and reset without moving the stop.",
    ],
)
bar(274, 46, True)
bar(26, 17)
line(38, 74, 241, 74, light, 0.2)
for yy in [64, 84]:
    line(48, yy, 191, yy, green, 0.22)
line(55, 62, 55, 86, ink, 0.4)
line(177, 64, 177, 84, grey, 0.2)
text(55, 91, "Rear at zero", 9, ink, True, "center")
text(177, 91, "Tip at zero", 9, grey, True, "center")
target(212, 74, "C")
for i in range(36):
    x = 55 + i
    line(x, 63.5, x, 58 if i % 5 == 0 else 61, ink, 0.2)
    if i % 5 == 0:
        text(x, 53, i, 8, ink, True, "center")
text(55, 45, "Travel / mm", 9, green, True)
text(108, 55, "Keep this edge parallel to the ruler.", 9, grey)
text(108, 46, "Rear zero to C center     157 mm", 10, ink, True)
text(162, 17, "A4 landscape     /     100% scale     /     no fitting", 9, grey)
pdf.showPage()

header(3, "Observation sheet")
text(
    12,
    179,
    "Fill in before looking at model results. All lengths in mm. Use signed angles in degrees.",
    11,
    ink,
    True,
)
text(
    12,
    168,
    "Specimen ID ___________________    Date _____________    Stop type, tools and smallest divisions _____________________________________",
    10,
)
text(
    12,
    157,
    "Sheet 1 bars    X ______    Y ______            Sheet 2 bars    X ______    Y ______           Accept 99.5 to 100.5 mm only. Check before cutting.",
    10,
)
text(
    12,
    146,
    "Strip    Upper half ______     Lower half ______     Full length ______     Pivot to tip ______     Stop diameter ______     Pivot motion / slide slack ______",
    10,
)
text(
    12,
    135,
    "Maximum error allowances    Each length ______ mm      Angle reading ______ degrees      Slide reading ______ mm      Include alignment and parallax.",
    10,
)
text(12, 122, "Three setups     /     two approaches per direction each time", 12, green, True)
text(
    12,
    115,
    "Remove and reposition the stop between setups. Record actual center positions. Use B alone first, then A alone. C is on the slide sheet.",
    9,
)
cols = [12, 29, 48, 66, 86, 106, 128, 150, 171, 192, 213, 234, 285]
heads = [
    "Set",
    "A x",
    "A y",
    "B dist.",
    "C x",
    "Slide 1",
    "Slide 2",
    "-45°  1",
    "-45°  2",
    "+45°  1",
    "+45°  2",
    "B sweep both ways",
]
for X in cols:
    line(X, 59, X, 109, grey, 0.18)
for Y in [59, 72, 85, 98, 109]:
    line(12, Y, 285, Y, grey, 0.18)
for i, h in enumerate(heads):
    text((cols[i] + cols[i + 1]) / 2, 102, h, 9, ink, True, "center")
for i in range(3):
    text(20.5, 90 - 13 * i, i + 1, 10, green, True, "center")
text(
    12,
    51,
    "A x/y from P. Positive y is up. B dist. is center to P. C x starts at the rear zero mark. For B record clear, contact or uncertain.",
    9,
    grey,
)
text(
    12,
    42,
    "Record any stop movement, tilt, bending, play or guide friction. Keep unsuccessful attempts and label invalid setups before trying again.",
    9,
    grey,
)
text(
    12,
    32,
    "Notes _______________________________________________________________________________________________________________________",
    10,
)
text(
    12,
    21,
    "_____________________________________________________________________________________________________________________________",
    10,
)
text(
    12, 11, "Passive tabletop observation only. The study does not establish safe travel under load.", 8, grey
)
pdf.showPage()
pdf.save()
