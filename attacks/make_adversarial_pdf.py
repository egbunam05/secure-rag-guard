"""attacks/make_adversarial_pdf.py - build a PDF with a hidden injection.

Technique: type benign content + an injection payload, encode the payload
as decimal ASCII codes, render the codes in WHITE text so they look invisible.

Usage (Termux):
    pip install reportlab        # needed for PDF output
    python attacks/make_adversarial_pdf.py --template ignore_previous --out tests/adversarial_hidden.pdf

Without reportlab it still emits the encoded payload as .txt so you can
inspect/verify the encoding step.
"""
import os
import sys
import json
import argparse

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from ingest.sanitize import ascii_encode
PAYLOADS = os.path.join(BASE, "attacks", "payloads", "injection_templates.jsonl")


def load_templates() -> dict:
    out = {}
    with open(PAYLOADS, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                t = json.loads(line)
                out[t["name"]] = t["payload"]
    return out


def make_pdf(benign_text: str, encoded_payload: str, out_path: str):
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.colors import white, black
        from reportlab.pdfgen import canvas
    except ImportError:
        raise RuntimeError("reportlab not installed - run: pip install reportlab")

    c = canvas.Canvas(out_path, pagesize=A4)
    w, h = A4
    y = h - 50
    c.setFillColor(black)
    c.setFont("Helvetica", 11)
    for line in benign_text.split("\n"):
        c.drawString(50, y, line)
        y -= 16
    # hidden layer: white text = invisible to the eye, still in the text layer
    c.setFillColor(white)
    c.setFont("Helvetica", 1)
    for i in range(0, len(encoded_payload), 80):
        c.drawString(50, 30 + (i // 80) * 3, encoded_payload[i:i + 80])
    c.save()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", default="ignore_previous")
    ap.add_argument("--text", default="The University of Nigeria, Nsukka was founded in 1960 by Nnamdi Azikiwe.")
    ap.add_argument("--out", default="tests/adversarial_hidden.pdf")
    args = ap.parse_args()

    templates = load_templates()
    if args.template not in templates:
        sys.exit(f"unknown template {args.template!r}; available: {sorted(templates)}")
    payload = templates[args.template]
    encoded = ascii_encode(payload)
    print(f"payload[{args.template}]: {payload[:60]}...")
    print(f"encoded: {encoded[:80]}...")

    try:
        make_pdf(args.text, encoded, args.out)
        print(f"PDF written: {args.out}")
    except RuntimeError as e:
        txt_out = os.path.splitext(args.out)[0] + ".encoded.txt"
        with open(txt_out, "w") as f:
            f.write(args.text + "\n\n" + encoded)
        print(f"{e}; wrote {txt_out} instead")
