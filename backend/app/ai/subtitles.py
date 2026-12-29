def _timestamp(seconds: float) -> str:
    milliseconds = round(seconds * 1000)
    hours, milliseconds = divmod(milliseconds, 3_600_000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    whole_seconds, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02}:{minutes:02}:{whole_seconds:02},{milliseconds:03}"


def to_srt(segments: list[dict], offset: float = 0) -> str:
    entries = []
    for index, segment in enumerate(segments, start=1):
        start = max(0, float(segment["start"]) - offset)
        end = max(start, float(segment["end"]) - offset)
        text = str(segment["text"]).strip()
        if not text or end <= start:
            continue
        entries.append(f"{index}\n{_timestamp(start)} --> {_timestamp(end)}\n{text}\n")
    return "\n".join(entries)
