"""PowerPoint rendering helpers for TranTu AI."""
from io import BytesIO

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR
from pptx.util import Inches, Pt


def build_presentation(data, slide_limit=20):
    """Render validated slide JSON into an editable 16:9 PowerPoint deck."""
    title = str(data.get("title") or "Bài thuyết trình")[:180]
    subtitle = str(data.get("subtitle") or "Được tạo bởi TranTu AI")[:220]
    slides_data = data.get("slides")
    if not isinstance(slides_data, list) or len(slides_data) < 3:
        raise ValueError("Invalid slide structure")

    deck = Presentation()
    deck.slide_width = Inches(13.333)
    deck.slide_height = Inches(7.5)
    blank = deck.slide_layouts[6]
    navy = RGBColor(17, 31, 57)
    teal = RGBColor(34, 177, 164)
    ink = RGBColor(35, 48, 67)
    muted = RGBColor(100, 116, 139)
    pale = RGBColor(239, 246, 249)
    white = RGBColor(255, 255, 255)

    def add_text(slide, x, y, w, h, value, size, color, bold=False):
        shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        frame = shape.text_frame
        frame.clear()
        frame.word_wrap = True
        frame.margin_left = Inches(0.04)
        frame.margin_right = Inches(0.04)
        frame.margin_top = Inches(0.02)
        frame.margin_bottom = Inches(0.02)
        paragraph = frame.paragraphs[0]
        paragraph.text = str(value)
        paragraph.font.name = "Aptos"
        paragraph.font.size = Pt(size)
        paragraph.font.bold = bold
        paragraph.font.color.rgb = color
        return shape

    for index, item in enumerate(slides_data[:slide_limit]):
        if not isinstance(item, dict):
            continue
        slide = deck.slides.add_slide(blank)
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = navy if index == 0 else white

        if index == 0:
            accent = slide.shapes.add_shape(
                MSO_SHAPE.RECTANGLE, 0, 0, Inches(0.22), deck.slide_height
            )
            accent.fill.solid()
            accent.fill.fore_color.rgb = teal
            accent.line.fill.background()
            add_text(slide, 0.95, 1.35, 10.9, 2.0, title, 34, white, True)
            add_text(slide, 1.0, 3.55, 10.4, 1.0, subtitle, 19, RGBColor(202, 220, 232))
            add_text(slide, 1.0, 6.55, 8.0, 0.35, "TRANTU AI  •  PRESENTATION", 10, teal, True)
            orb = slide.shapes.add_shape(
                MSO_SHAPE.OVAL, Inches(10.65), Inches(4.55), Inches(1.15), Inches(1.15)
            )
            orb.fill.solid()
            orb.fill.fore_color.rgb = teal
            orb.line.fill.background()
            continue

        top = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE, 0, 0, deck.slide_width, Inches(0.13)
        )
        top.fill.solid()
        top.fill.fore_color.rgb = teal
        top.line.fill.background()
        add_text(slide, 0.72, 0.48, 11.8, 0.72,
                 str(item.get("title") or "Nội dung")[:180], 27, navy, True)
        slide_subtitle = str(item.get("subtitle") or "").strip()
        if slide_subtitle:
            add_text(slide, 0.76, 1.25, 11.7, 0.48, slide_subtitle[:240], 13, muted)

        card = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.72), Inches(1.92),
            Inches(11.9), Inches(4.72)
        )
        card.fill.solid()
        card.fill.fore_color.rgb = pale
        card.line.color.rgb = RGBColor(225, 235, 240)
        frame = card.text_frame
        frame.clear()
        frame.word_wrap = True
        frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        frame.margin_left = Inches(0.48)
        frame.margin_right = Inches(0.38)
        frame.margin_top = Inches(0.24)
        frame.margin_bottom = Inches(0.2)
        bullets = item.get("bullets") or []
        if not isinstance(bullets, list):
            bullets = [str(bullets)]
        bullets = [str(value).strip() for value in bullets if str(value).strip()][:6]
        if not bullets:
            bullets = ["Nội dung đang được cập nhật."]
        for bullet_index, bullet in enumerate(bullets):
            paragraph = frame.paragraphs[0] if bullet_index == 0 else frame.add_paragraph()
            paragraph.text = "•  " + bullet[:500]
            paragraph.space_after = Pt(19)
            paragraph.font.name = "Aptos"
            paragraph.font.size = Pt(19 if len(bullets) <= 4 else 16)
            paragraph.font.color.rgb = ink

        add_text(slide, 0.76, 6.92, 8.5, 0.28,
                 "TRANTU AI  •  " + title[:70], 8, muted)
        add_text(slide, 11.85, 6.88, 0.65, 0.3, f"{index + 1:02d}", 10, teal, True)

    output = BytesIO()
    deck.save(output)
    output.seek(0)
    return output
