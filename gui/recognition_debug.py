"""Small, UI independent records for live recognition visualization."""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class RecognitionBox:
    x: int
    y: int
    w: int
    h: int
    label: str
    score: float | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def _rect(value) -> tuple[int, int, int, int] | None:
    try:
        x, y, width, height = (int(part) for part in value)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return x, y, width, height


def ocr_debug_event(results: list[dict], roi) -> dict:
    boxes = []
    for item in results[:80]:
        rect = _rect(item.get("box"))
        if rect is None:
            continue
        x, y, width, height = rect
        boxes.append(
            RecognitionBox(
                x,
                y,
                width,
                height,
                str(item.get("text", ""))[:28],
                float(item.get("score", 0)),
            ).as_dict()
        )
    return {"source": "OCR", "roi": _rect(roi), "boxes": boxes}


def pipeline_debug_event(name: str, detail) -> dict | None:
    boxes = []
    for item in detail.filtered_results[:80]:
        rect = _rect(getattr(item, "box", None))
        if rect is None:
            continue
        x, y, width, height = rect
        boxes.append(
            RecognitionBox(
                x,
                y,
                width,
                height,
                str(getattr(item, "text", name))[:28],
                float(item.score) if hasattr(item, "score") else None,
            ).as_dict()
        )
    if not boxes and detail.hit:
        rect = _rect(detail.box)
        if rect is not None:
            boxes.append(RecognitionBox(*rect, name).as_dict())
    if not boxes:
        return None
    return {"source": name, "roi": None, "boxes": boxes}
