"""PDF di approfondimento: le notizie del podcast, con riassunto e link alle fonti."""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (HRFlowable, KeepTogether, Paragraph,
                                SimpleDocTemplate, Spacer)

INK = colors.HexColor("#1f2933")
MUTED = colors.HexColor("#6b7280")
ACCENT = colors.HexColor("#b4532a")   # terracotta
RULE = colors.HexColor("#e5e1da")

# I font standard del PDF coprono l'alfabeto latino (accenti compresi) ma non tutto
# Unicode: sostituisco i caratteri più comuni che non saprebbero disegnare.
_REPL = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-",
         "—": "-", "…": "...", " ": " ", "•": "-", " ": " "}


def _safe(text: str) -> str:
    text = "".join(_REPL.get(ch, ch) for ch in (text or ""))
    text = text.encode("cp1252", "replace").decode("cp1252")
    return escape(text)


def _styles() -> dict[str, ParagraphStyle]:
    def S(name, **kw):
        kw.setdefault("fontName", "Helvetica")
        kw.setdefault("textColor", INK)
        return ParagraphStyle(name, **kw)

    return {
        "kicker": S("kicker", fontSize=9, leading=12, textColor=ACCENT,
                                 alignment=TA_CENTER, spaceAfter=2),
        "title": S("title", fontName="Helvetica-Bold", fontSize=24,
                                leading=28, alignment=TA_CENTER, spaceAfter=4),
        "date": S("date", fontSize=11, leading=14, textColor=MUTED,
                               alignment=TA_CENTER),
        "section": S("section", fontName="Helvetica-Bold", textColor=ACCENT,
                                  fontSize=12, leading=15, spaceBefore=14, spaceAfter=6),
        "headline": ParagraphStyle("headline", fontName="Helvetica-Bold", textColor=INK,
                                   fontSize=12.5, leading=16, spaceAfter=3),
        "body": S("body", fontSize=10.5, leading=15, spaceAfter=4),
        "source": S("source", fontSize=9, leading=12.5, textColor=MUTED,
                                 leftIndent=8),
        "footer": S("footer", fontSize=8.5, leading=11, textColor=MUTED,
                                 alignment=TA_CENTER),
    }


def build_pdf(dest: Path, stories: list[dict], categories: list[dict],
              title: str, date_label: str, listener: str) -> Path:
    st = _styles()
    names = {c["id"]: c["name"] for c in categories}
    order = [c["id"] for c in categories]

    doc = SimpleDocTemplate(str(dest), pagesize=A4, title=f"{title} - {date_label}",
                            author="Rassegna", leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=18 * mm, bottomMargin=16 * mm)
    flow = [
        Paragraph(_safe(f"PER {listener.upper()}"), st["kicker"]),
        Paragraph(_safe(title), st["title"]),
        Paragraph(_safe(date_label.capitalize()), st["date"]),
        Spacer(1, 6 * mm),
        HRFlowable(width="100%", thickness=0.8, color=RULE),
    ]

    # raggruppo per categoria, nell'ordine di config.yaml (le sconosciute in fondo)
    groups: dict[str, list[dict]] = {}
    for s in stories:
        groups.setdefault(s.get("categoria", ""), []).append(s)
    keys = [k for k in order if k in groups] + [k for k in groups if k not in order]

    for key in keys:
        flow.append(Paragraph(_safe(names.get(key, key or "Altre notizie").upper()), st["section"]))
        for s in groups[key]:
            block = [Paragraph(_safe(s["titolo"]), st["headline"]),
                     Paragraph(_safe(s["approfondimento"]), st["body"])]
            for f in s.get("fonti", []):
                label = f"{_safe(f['nome'])}: {_safe(f['titolo'])}"
                if f.get("link"):
                    label = (f'{label} - <link href="{escape(f["link"])}" color="#b4532a">'
                             f"<u>leggi l'articolo</u></link>")
                block.append(Paragraph(label, st["source"]))
            block.append(Spacer(1, 4 * mm))
            flow.append(KeepTogether(block))
        flow.append(HRFlowable(width="100%", thickness=0.5, color=RULE, spaceBefore=2))

    flow += [Spacer(1, 6 * mm),
             Paragraph("Riassunti scritti con l'aiuto dell'IA a partire dalle fonti citate. "
                       "Per i dettagli fa fede l'articolo originale.", st["footer"])]
    doc.build(flow)
    return dest
