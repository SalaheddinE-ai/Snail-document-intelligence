# ruff: noqa: E501
"""Print the realistic corpus to PDF with a browser.

The documents are fictional and written here as HTML, so their origin is known.
The PDFs are committed: running the evaluation needs no browser. Rebuild with:

    pip install playwright
    python scripts/build_realistic_corpus.py --channel msedge

``dev`` documents may be looked at while working on the extractor. ``held_out``
documents were written before the extractor was changed and are only for
measuring; ``test-01`` to ``test-10`` moved to ``dev`` after their first run. A field expected as ``null`` must not be proposed: it is absent,
impossible or ambiguous.
"""

from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parents[1] / "src" / "snail" / "evaluation" / "realistic"
CSS = """<style>
body{font:12px Arial;margin:44px;color:#111} h1{font-size:21px} h2{font-size:15px}
table{border-collapse:collapse;width:100%;margin:10px 0} td,th{border:1px solid #333;padding:5px 7px;
text-align:left;vertical-align:top} .tight p{margin:0;line-height:1.35} .small{font-size:9px;color:#444}
.serif{font-family:Georgia;font-size:13px} .cols{column-count:2;column-gap:36px}
.up td{font-size:13px} .up small{display:block;font-size:8px;color:#333}
</style>"""
TEXT = "The pump shall be inspected every 500 hours and the result logged by the operator on duty. "
TEXTE = "La pompe doit être contrôlée toutes les 500 heures et le résultat noté par l'opérateur. "


def table(*rows: list[str]) -> str:
    return "<table>" + "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows
    ) + "</table>"


def lines(*items: str) -> str:
    return "".join(f"<p>{item}</p>" for item in items)


def gold(
    reference: str | None, title: str | None, revision: str | None, issue_date: str | None
) -> dict[str, str | None]:
    return {
        "reference": reference, "title": title, "revision": revision, "issue_date": issue_date
    }


PUMP = lines(
    "Document ID: SPC-2026-101", "Title: Pump maintenance manual", "Revision: 2.1",
    "Issue date: 2026-03-14",
)
PUMP_GOLD = gold("SPC-2026-101", "Pump maintenance manual", "2.1", "2026-03-14")

# id -> (what it checks, html, picture html or None, rotation of the picture, expected)
Doc = tuple[str, str, str | None, float, dict[str, str | None]]
DEV: dict[str, Doc] = {
    "dev-01": ("plain labelled lines", PUMP + f"<p>{TEXT * 6}</p>", None, 0, PUMP_GOLD),
    "dev-02": (
        "title block: label and value in neighbouring cells",
        "<h1>Pump maintenance manual</h1>" + table(
            ["Document ID:", "SPC-2026-101", "Revision:", "2.1"],
            ["Title:", "Pump maintenance manual", "Issue date:", "2026-03-14"],
        ) + f"<p>{TEXT * 6}</p>", None, 0, PUMP_GOLD,
    ),
    "dev-03": (
        "French labels and date",
        lines("Référence : MNT-2026-014", "Titre : Manuel de maintenance de la pompe",
              "Révision : B", "Date d'émission : 14/03/2026") + f"<p>{TEXTE * 6}</p>", None, 0,
        gold("MNT-2026-014", "Manuel de maintenance de la pompe", "B", "2026-03-14"),
    ),
    "dev-04": (
        "other usual wordings",
        lines("Document No. SPC-2026-101", "Title - Pump maintenance manual", "Rev. C",
              "Issued: 14 March 2026") + f"<p>{TEXT * 6}</p>", None, 0,
        gold("SPC-2026-101", "Pump maintenance manual", "C", "2026-03-14"),
    ),
    "dev-05": (
        "title on several lines",
        "<div style='width:270px'>" + lines(
            "Document ID: SPC-2026-101",
            "Title: Pump maintenance manual for high pressure cooling circuits of rolling mill "
            "number four", "Revision: 2.1", "Issue date: 2026-03-14",
        ) + f"</div><p>{TEXT * 6}</p>", None, 0,
        gold("SPC-2026-101", "Pump maintenance manual for high pressure cooling circuits of "
             "rolling mill number four", "2.1", "2026-03-14"),
    ),
    "dev-06": (
        "revision history under the current revision",
        PUMP + f"<p>{TEXT * 4}</p><h2>Revision history</h2>" + table(
            ["Revision", "Date", "Change"], ["1.0", "2024-01-10", "First issue"],
            ["2.0", "2025-05-02", "New seal"], ["2.1", "2026-03-14", "Torque values"],
        ), None, 0, PUMP_GOLD,
    ),
    "dev-07": (
        "a little text above a scanned page",
        "<p>CONFIDENTIAL - ACME Industries - page 1 of 1 - do not copy</p>{picture}",
        "<div style='font-size:19px'>" + PUMP + "</div>", 0, PUMP_GOLD,
    ),
    "dev-08": (
        "title block: label above the value in the same cell",
        "<div class='up'>" + table(
            ["<small>TITLE</small>Cooling circuit diagram", "<small>DOCUMENT NO.</small>DWG-7710-15"],
            ["<small>ISSUE DATE</small>02 Feb 2026", "<small>REV.</small>D"],
        ) + f"</div><p>{TEXT * 6}</p>", None, 0,
        gold("DWG-7710-15", "Cooling circuit diagram", "D", "2026-02-02"),
    ),
    "dev-09": (
        "two columns",
        f"<div class='cols'><p>{TEXT * 9}</p>" + PUMP + f"<p>{TEXT * 9}</p></div>", None, 0,
        PUMP_GOLD,
    ),
    "dev-10": (
        "impossible date, no revision",
        lines("Document ID: SPC-2026-101", "Title: Pump maintenance manual",
              "Issue date: 2026-13-45") + f"<p>{TEXT * 6}</p>", None, 0,
        gold("SPC-2026-101", "Pump maintenance manual", None, None),
    ),
}
HELD_OUT: dict[str, Doc] = {
    "test-01": (
        "French title block, title on two lines inside its cell",
        "<div style='width:460px'>" + table(
            ["Titre", "Procédure de contrôle des échangeurs thermiques de la ligne de laminage 3",
             "Réf.", "PRC-0042-LAM"],
            ["Date", "05/11/2026", "Indice", "C"],
        ) + f"</div><p>{TEXTE * 6}</p>", None, 0,
        gold("PRC-0042-LAM", "Procédure de contrôle des échangeurs thermiques de la ligne de "
             "laminage 3", "C", "2026-11-05"),
    ),
    "test-02": (
        "French title block, label above the value",
        "<div class='up serif'>" + table(
            ["<small>Désignation</small>Schéma électrique armoire A2",
             "<small>N° de document</small>ELE-2026-207"],
            ["<small>Date d'émission</small>21/01/2026", "<small>Indice de révision</small>4"],
        ) + f"</div><p>{TEXTE * 6}</p>", None, 0,
        gold("ELE-2026-207", "Schéma électrique armoire A2", "4", "2026-01-21"),
    ),
    "test-03": (
        "short English labels, serif font",
        "<div class='serif'>" + lines("Doc. No: QA-118-R", "Subject: Weld inspection plan",
        "Rev: 07", "Date of issue: 9 July 2026") + f"<p>{TEXT * 6}</p></div>", None, 0,
        gold("QA-118-R", "Weld inspection plan", "07", "2026-07-09"),
    ),
    "test-04": (
        "scanned title block pasted under a digital heading",
        "<h1>Supplier documents</h1><p>Received by e-mail and filed as is.</p>{picture}",
        "<div style='font-size:17px'>" + table(
            ["Document No.", "VAL-3300-08"], ["Title", "Butterfly valve data sheet"],
            ["Revision", "1.4"], ["Issue date", "2026-06-30"],
        ) + "</div>", 0,
        gold("VAL-3300-08", "Butterfly valve data sheet", "1.4", "2026-06-30"),
    ),
    "test-05": (
        "scanned page, tilted by one degree",
        "{picture}", "<div style='font-size:18px'>" + lines(
            "Reference: RPT-2026-055", "Title: Vibration survey of compressor K2",
            "Revision: 3", "Issue date: 2026-08-19", TEXT * 3) + "</div>", 1,
        gold("RPT-2026-055", "Vibration survey of compressor K2", "3", "2026-08-19"),
    ),
    "test-06": (
        "three pages with the reference repeated in the header",
        "".join(
            "<div style='page-break-after:always'><p class='small'>Document ID: STD-0815-02 "
            f"&nbsp;&nbsp; Rev. 5</p>{first}<p>{TEXT * 12}</p></div>"
            for first in ("<h1>Lubrication standard</h1>" + lines(
                "Title: Lubrication standard", "Issue date: 2026-02-11"), "", "")
        ), None, 0,
        gold("STD-0815-02", "Lubrication standard", "5", "2026-02-11"),
    ),
    "test-07": (
        "ambiguous date: 3 April or 4 March",
        lines("Document ID: SPC-2026-310", "Title: Gasket specification", "Revision: 1",
              "Issue date: 03/04/2026") + f"<p>{TEXT * 6}</p>", None, 0,
        gold("SPC-2026-310", "Gasket specification", "1", None),
    ),
    "test-08": (
        "title only as a heading, no revision",
        "<h1>Emergency stop wiring guide</h1>" + lines("Document ID: WIR-2026-019",
        "Issue date: 2026-05-27") + f"<p>{TEXT * 6}</p>", None, 0,
        gold("WIR-2026-019", "Emergency stop wiring guide", None, "2026-05-27"),
    ),
    "test-09": (
        "another document quoted in the text",
        lines("Document ID: SPC-2026-411", "Title: Bearing replacement procedure",
              "Revision: 2", "Issue date: 2026-09-01",
              "This procedure replaces the previous one (Document ID: SPC-2019-007, "
              "Revision: 9), withdrawn on 2026-08-31.") + f"<p>{TEXT * 6}</p>", None, 0,
        gold("SPC-2026-411", "Bearing replacement procedure", "2", "2026-09-01"),
    ),
    "test-10": (
        "tight lines, title on two lines followed at once by the next label",
        "<div class='tight' style='width:300px'>" + lines(
            "Document ID: SPC-2026-520",
            "Title: Hydraulic press safety checks before every production shift",
            "Revision: 6.0", "Issue date: 2026-10-15",
        ) + f"</div><p>{TEXT * 6}</p>", None, 0,
        gold("SPC-2026-520", "Hydraulic press safety checks before every production shift",
             "6.0", "2026-10-15"),
    ),
}


# Written after the first measurement, before fixing what it had shown.
HELD_OUT_2: dict[str, Doc] = {
    "test-11": (
        "drawing title block at the bottom right of the page",
        "<div style='height:760px'></div><div style='width:330px;margin-left:auto;font-size:10px'>"
        + table(["Title", "Shaft seal assembly"], ["Drawing No.", "DRW-4410-C2"], ["Drawn by", "K. Smith"],
                ["Rev", "B"], ["Date", "2026-04-22"]) + "</div>", None, 0,
        gold("DRW-4410-C2", "Shaft seal assembly", "B", "2026-04-22"),
    ),
    "test-12": (
        "labels and values in two columns without lines",
        "".join(f"<div style='display:flex;margin:5px 0'><b style='width:170px'>{a}</b><span>{b}</span></div>"
                for a, b in (("Document number", "SOP-0093"), ("Document title", "Cleaning of storage tanks"),
                             ("Revision", "12"), ("Date of issue", "18 Aug 2026"), ("Owner", "Quality department")))
        + f"<p>{TEXT * 6}</p>", None, 0,
        gold("SOP-0093", "Cleaning of storage tanks", "12", "2026-08-18"),
    ),
    "test-13": (
        "French letter head with tight lines",
        "<div class='tight serif'>" + lines("Réf. : NT/2026/118", "Objet : Mise à jour du plan de graissage",
        "Version : 1.3", "Émis le : 3 septembre 2026", "Rédacteur : service maintenance") + f"</div><p>{TEXTE * 6}</p>",
        None, 0, gold("NT/2026/118", "Mise à jour du plan de graissage", "1.3", "2026-09-03"),
    ),
    "test-14": (
        "scanned French title block, whole page",
        "{picture}", "<div style='font-size:18px'>" + table(["Titre", "Plan de maintenance du convoyeur"],
        ["Référence", "PLM-2026-031"], ["Indice", "A"], ["Date d'édition", "12/10/2026"]) + f"<p>{TEXTE * 3}</p></div>", 0,
        gold("PLM-2026-031", "Plan de maintenance du convoyeur", "A", "2026-10-12"),
    ),
    "test-15": (
        "tight table with people and approval rows",
        "<style>td{padding:1px 5px}</style>" + table(["Subject", "Crane load test"], ["Approved by", "J. Doe"],
        ["Document ID", "TST-77-2026"], ["Revision", "3"], ["Issued on", "2026-07-02"]) + f"<p>{TEXT * 6}</p>", None, 0,
        gold("TST-77-2026", "Crane load test", "3", "2026-07-02"),
    ),
    "test-16": (
        "several dates",
        lines("Document ID: SPC-2026-640", "Title: Flange torque table", "Revision: 2.0", "Print date: 2026-12-01",
              "Issue date: 2026-11-12", "Next review date: 2027-11-12") + f"<p>{TEXT * 6}</p>", None, 0,
        gold("SPC-2026-640", "Flange torque table", "2.0", "2026-11-12"),
    ),
    "test-17": (
        "title on three lines in a narrow cell, other rows under it",
        "<div style='width:300px'>" + table(["Reference", "GDE-2026-009"],
        ["Title", "Guide for the safe isolation of electrical and hydraulic energy sources before maintenance"],
        ["Revision", "1.1"], ["Issue date", "2026-03-30"]) + f"</div><p>{TEXT * 6}</p>", None, 0,
        gold("GDE-2026-009", "Guide for the safe isolation of electrical and hydraulic energy sources before maintenance",
             "1.1", "2026-03-30"),
    ),
    "test-18": (
        "bilingual labels",
        table(["Document No. / N° de document", "BIL-2026-012"], ["Title / Titre", "Boiler start-up checklist"],
              ["Rev. / Rév.", "E"], ["Issue date / Date d'émission", "2026-06-08"]) + f"<p>{TEXT * 6}</p>", None, 0,
        gold("BIL-2026-012", "Boiler start-up checklist", "E", "2026-06-08"),
    ),
    "test-19": (
        "a letter without any of the fields",
        lines("Dear colleagues,", "The title of the next meeting will be sent on Monday. The revision of the budget "
              "is not finished, and the date is still open.", "Reference values are given for information only.",
              "Best regards,") + f"<p>{TEXT * 4}</p>", None, 0, gold(None, None, None, None),
    ),
    "test-20": (
        "a replaced document named on its own line",
        lines("Document ID: SPC-2026-702", "Supersedes document no: SPC-2021-115", "Title: Coupling alignment",
              "Previous title: Alignment of couplings", "Revision: 4", "Issue date: 2026-01-19") + f"<p>{TEXT * 6}</p>",
        None, 0, gold("SPC-2026-702", "Coupling alignment", "4", "2026-01-19"),
    ),
}


def main() -> None:
    from playwright.sync_api import sync_playwright

    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--channel", default=None, help="installed browser, e.g. msedge")
    channel = options.parse_args().channel
    index: list[dict[str, Any]] = []
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=channel)
        page = browser.new_page(viewport={"width": 760, "height": 900}, device_scale_factor=2)
        for split, docs in (("dev", {**DEV, **HELD_OUT}), ("held_out", HELD_OUT_2)):
            for name, (checks, html, picture, angle, expected) in docs.items():
                if picture is not None:
                    page.set_content(CSS + f"<div id='p' style='padding:24px;background:#fff'>{picture}</div>")
                    data = base64.b64encode(page.locator("#p").screenshot(type="jpeg", quality=80))
                    html = html.replace("{picture}", "<img style='width:92%;margin:16px 0;"
                                        f"transform:rotate({angle}deg)' "
                                        f"src='data:image/jpeg;base64,{data.decode()}'>")
                page.set_content(CSS + html)
                page.pdf(path=OUT / f"{name}.pdf", format="A4")
                index.append({"id": name, "split": split, "checks": checks,
                              "scanned": picture is not None, "expected": expected})
        browser.close()
    (OUT / "golden.json").write_text(
        json.dumps(index, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"{len(index)} documents written to {OUT}")


if __name__ == "__main__":
    main()
