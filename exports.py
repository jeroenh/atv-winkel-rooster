"""Write a color-coded PDF and individual iCalendar files for a schedule."""

import colorsys
from datetime import date, datetime, timezone
import hashlib
from pathlib import Path
import re
from zoneinfo import ZoneInfo


PAGE_WIDTH = 842
PAGE_HEIGHT = 595
ROW_HEIGHT = 20
ROWS_PER_PANEL = 24
PANELS_PER_PAGE = 3
_COLORBLIND_PALETTE = (
    (230, 159, 0),   # orange
    (86, 180, 233),  # sky blue
    (0, 158, 115),   # bluish green
    (240, 228, 66),  # yellow
    (0, 114, 178),   # blue
    (213, 94, 0),    # vermillion
    (204, 121, 167), # reddish purple
    (0, 0, 0),       # black
)


def _volunteers(result):
    schedule = result["schedule"]
    return list(dict.fromkeys(
        [*result.get("saturday_counts", {})]
        + [name for entry in schedule for name in entry["volunteers"]]
    ))


def _color(index):
    color = _COLORBLIND_PALETTE[index % len(_COLORBLIND_PALETTE)]
    return tuple(round(channel / 255 * 0.45 + 0.55, 3) for channel in color)


def _distinct_colors(volunteers):
    colors = {}
    used = set()
    grid_size = 451
    grid_colors_checked = 0

    for index, name in enumerate(volunteers):
        if index < len(_COLORBLIND_PALETTE):
            color = _color(index)
        else:
            color = None
            extra_index = index - len(_COLORBLIND_PALETTE)
            for attempt in range(1000):
                hue = (
                    0.08
                    + extra_index * 0.618033988749895
                    + attempt * 0.013
                ) % 1
                saturation = 0.58
                lightness = 0.72
                red, green, blue = colorsys.hls_to_rgb(hue, lightness, saturation)
                candidate = tuple(
                    round(channel * 0.45 + 0.55, 3)
                    for channel in (red, green, blue)
                )
                if candidate in used:
                    continue
                color = candidate
                break
            if color is None:
                for serial in range(grid_colors_checked, grid_size ** 3):
                    red_index = serial % grid_size
                    green_index = (serial // grid_size) % grid_size
                    blue_index = (serial // grid_size // grid_size) % grid_size
                    candidate = tuple(
                        round((550 + channel) / 1000, 3)
                        for channel in (red_index, green_index, blue_index)
                    )
                    grid_colors_checked = serial + 1
                    if candidate not in used:
                        color = candidate
                        break

        if color is None:
            raise ValueError("Cannot create distinct colors for all volunteers")
        colors[name] = color
        used.add(color)

    return colors


def _pdf_string(value):
    try:
        return value.encode("cp1252").hex().upper()
    except UnicodeEncodeError as error:
        raise ValueError(
            f"PDF cannot display {error.object[error.start]!r}; use Western European characters"
        ) from None


def _text(x, y, value, *, size=8, font="F1", width=None):
    value = str(value)
    if width is None:
        width = 300
    fitted_size = min(size, max(4, width / max(1, len(value) * 0.56)))
    estimated_width = len(value) * fitted_size * 0.56
    x += max(0, (width - estimated_width) / 2)
    return (
        f"BT /{font} {fitted_size:.2f} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm "
        f"<{_pdf_string(value)}> Tj ET\n"
    )


def _pdf_page(rows, colors, page_number, page_count, start, end):
    margin = 28
    panel_gap = 20
    panel_width = (PAGE_WIDTH - margin * 2 - panel_gap) / PANELS_PER_PAGE
    date_width = 100
    volunteer_width = (panel_width - date_width) / 2

    content = ["0.85 G 0.6 w\n"]
    content.append(_text(margin, PAGE_HEIGHT - 30, "ATV Winkel Rooster", size=15, font="F2"))
    content.append(_text(margin + 220, PAGE_HEIGHT - 28, f"{start} to {end}", size=9))
    content.append(_text(PAGE_WIDTH - margin - 60, PAGE_HEIGHT - 28,
                         f"Page {page_number} of {page_count}", size=8, width=60))

    header_top = PAGE_HEIGHT - 48
    headers = ("Datum", "Persoon 1", "Persoon 2")
    for panel in range(PANELS_PER_PAGE):
        x_start = margin + panel * (panel_width + panel_gap)
        x_positions = (x_start, x_start + date_width, x_start + date_width + volunteer_width)
        widths = (date_width, volunteer_width, volunteer_width)
        panel_rows = rows[panel * ROWS_PER_PANEL:(panel + 1) * ROWS_PER_PANEL]
        if not panel_rows:
            continue
        for index, (label, width) in enumerate(zip(headers, widths)):
            x = x_positions[index]
            content.append(f"{x:.2f} {header_top - ROW_HEIGHT:.2f} {width:.2f} {ROW_HEIGHT} re S\n")
            content.append(_text(x + 2, header_top - 13, label, size=8, font="F2", width=width - 4))

        for row, (day, assigned) in enumerate(panel_rows):
            top = header_top - ROW_HEIGHT * (row + 1)
            cells = (day, *assigned, *([""] * (2 - len(assigned))))
            for column, (value, width) in enumerate(zip(cells, widths)):
                x = x_positions[column]
                y = top - ROW_HEIGHT
                if column and value:
                    red, green, blue = colors[value]
                    content.append(
                        f"{red:.3f} {green:.3f} {blue:.3f} rg "
                        f"{x + 0.5:.2f} {y + 0.5:.2f} {width - 1:.2f} {ROW_HEIGHT - 1} re f\n"
                    )
                content.append(f"0.85 G {x:.2f} {y:.2f} {width:.2f} {ROW_HEIGHT} re S\n")
                if value:
                    content.append("0 g\n")
                    content.append(_text(x + 2, y + 7, value, size=8, width=width - 4))

    stream = "".join(content).encode("ascii")
    return (
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
        f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents "
    ), stream


def write_pdf(result, output_path):
    """Write a three-column table with a distinct color for each volunteer."""
    schedule = result["schedule"]
    volunteers = _volunteers(result)
    colors = _distinct_colors(volunteers)
    rows = []
    for entry in schedule:
        assigned = entry["volunteers"]
        rows.extend((entry["date"], assigned[index:index + 2])
                    for index in range(0, len(assigned), 2))
        if not assigned:
            rows.append((entry["date"], []))
    rows_per_page = ROWS_PER_PANEL * PANELS_PER_PAGE
    chunks = [rows[index:index + rows_per_page]
              for index in range(0, len(rows), rows_per_page)] or [[]]
    dates = [entry["date"] for entry in schedule]
    start, end = (dates[0], dates[-1]) if dates else ("", "")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",  # Filled with the page tree after page object numbers are known.
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]
    page_numbers = []
    for page_number, page_rows in enumerate(chunks, 1):
        page_prefix, stream = _pdf_page(
            page_rows, colors, page_number, len(chunks), start, end
        )
        page_number_in_pdf = len(objects) + 1
        content_number = page_number_in_pdf + 1
        page_numbers.append(page_number_in_pdf)
        objects.append((page_prefix + f"{content_number} 0 R >>").encode("ascii"))
        objects.append(
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream + b"endstream"
        )

    kids = " ".join(f"{number} 0 R" for number in page_numbers)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_numbers)} >>".encode("ascii")
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for number, body in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode("ascii"))
        output.extend(body)
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    Path(output_path).write_bytes(output)


def _escape_ics(value):
    return (value.replace("\\", "\\\\").replace("\r\n", "\\n")
            .replace("\r", "\\n").replace("\n", "\\n")
            .replace(",", "\\,").replace(";", "\\;"))


def _fold_ics_line(line):
    parts = []
    current = ""
    for character in line:
        candidate = current + character
        if len(candidate.encode("utf-8")) > 75:
            parts.append(current)
            current = " " + character
        else:
            current = candidate
    parts.append(current)
    return "\r\n".join(parts)


def _calendar(name, entries):
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    amsterdam = ZoneInfo("Europe/Amsterdam")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//ATV Winkel Rooster//ATV Winkel Rooster//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_escape_ics(name)} - winkelrooster",
    ]
    for entry in entries:
        day = date.fromisoformat(entry["date"])
        start = datetime(day.year, day.month, day.day, 10, tzinfo=amsterdam)
        end = datetime(day.year, day.month, day.day, 12, 30, tzinfo=amsterdam)
        start_utc = start.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        end_utc = end.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        partners = [person for person in entry["volunteers"] if person != name]
        description = f"Ingeroosterd als vrijwilliger: {name}"
        if partners:
            description += f"\nSamen met: {', '.join(partners)}"
        uid = hashlib.sha256(f"{name}\0{day.isoformat()}".encode("utf-8")).hexdigest()
        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{uid}@atv-winkel-rooster",
            f"DTSTAMP:{timestamp}",
            f"DTSTART:{start_utc}",
            f"DTEND:{end_utc}",
            "SUMMARY:Vrijwilligersdienst",
            f"DESCRIPTION:{_escape_ics(description)}",
            "END:VEVENT",
        ])
    lines.append("END:VCALENDAR")
    return "".join(_fold_ics_line(line) + "\r\n" for line in lines)


def write_ics(result, output_dir):
    """Write one calendar file for every volunteer in the schedule or counts."""
    schedule = result["schedule"]
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    used_names = set()
    for name in _volunteers(result):
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip(".-") or "volunteer"
        filename = safe_name
        suffix = 2
        while filename.casefold() in used_names:
            filename = f"{safe_name}-{suffix}"
            suffix += 1
        used_names.add(filename.casefold())
        entries = [entry for entry in schedule if name in entry["volunteers"]]
        path = output_dir / f"{filename}.ics"
        path.write_text(_calendar(name, entries), encoding="utf-8", newline="")
        paths.append(path)
    return paths
