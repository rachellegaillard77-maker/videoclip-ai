import re
from collections.abc import Sequence

INFORMATION_CUES = {
    "because", "therefore", "first", "second", "means", "example", "important",
    "parce", "donc", "premier", "première", "deuxième", "signifie", "exemple", "important",
}
HUMOR_CUES = {
    "haha", "hahaha", "lol", "funny", "joke", "kidding", "laugh",
    "rire", "rigole", "blague", "drôle", "marrant", "haha",
}
EMOTION_CUES = {
    "love", "afraid", "happy", "sad", "proud", "amazing", "incredible",
    "aime", "peur", "heureux", "heureuse", "triste", "fier", "fière", "incroyable", "émouvant",
}
WORD_PATTERN = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.UNICODE)


def _category(text: str) -> tuple[str, list[str]]:
    words = {word.casefold() for word in WORD_PATTERN.findall(text)}
    groups = (
        ("informatif", INFORMATION_CUES, "repères explicatifs dans le texte"),
        ("humoristique", HUMOR_CUES, "mots associés à l'humour ou au rire"),
        ("émotionnel", EMOTION_CUES, "mots associés à une émotion"),
    )
    matches = [(label, cues & words, reason) for label, cues, reason in groups]
    matches = [match for match in matches if match[1]]
    if not matches:
        return "conversation", []
    label, cues, reason = max(matches, key=lambda match: len(match[1]))
    return label, [reason, f"terme repéré : {sorted(cues)[0]}"]


def _candidate(segments: Sequence[dict], duration: float) -> dict:
    text = " ".join(segment["text"] for segment in segments).strip()
    words = WORD_PATTERN.findall(text)
    category, reasons = _category(text)
    punctuation = sum(text.count(mark) for mark in "?!")
    duration_score = max(0, 20 - abs(duration - 35) * 0.5)
    density_score = min(30, len(words) * 0.6)
    score = min(100, round(25 + duration_score + density_score + min(15, punctuation * 5) + len(reasons) * 10))
    title_source = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0]
    title_words = title_source.split()[:9]
    title = " ".join(title_words).strip(" ,.!?") or "Extrait de la vidéo"
    if len(title_source.split()) > 9:
        title += "…"
    description = text[:280].strip()
    if len(text) > 280:
        description = description.rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"
    return {
        "start": round(max(0, segments[0]["start"]), 2),
        "end": round(min(duration, segments[-1]["end"]), 2),
        "duration": round(min(duration, segments[-1]["end"]) - max(0, segments[0]["start"]), 2),
        "transcript": text,
        "title": title,
        "description": description,
        "category": category,
        "score": score,
        "reasons": reasons or ["passage intelligible, proposé selon sa densité de parole"],
        "segments": [
            {key: value for key, value in segment.items() if key in {"start", "end", "text", "words"}}
            for segment in segments
        ],
    }


def select_highlights(
    transcript_segments: list[dict],
    video_duration: float,
    min_clip_seconds: float = 15,
    max_clip_seconds: float = 60,
    max_clips: int = 5,
) -> list[dict]:
    ordered = sorted(
        (
            {
                **segment,
                "start": max(0, float(segment["start"])),
                "end": min(video_duration, float(segment["end"])),
            }
            for segment in transcript_segments
            if float(segment["end"]) > 0 and float(segment["start"]) < video_duration
        ),
        key=lambda segment: segment["start"],
    )
    ordered = [segment for segment in ordered if segment["end"] > segment["start"]]
    groups: list[list[dict]] = []
    current: list[dict] = []
    for segment in ordered:
        if current and segment["end"] - current[0]["start"] > max_clip_seconds:
            groups.append(current)
            current = []
        current.append(segment)
        if segment["end"] - current[0]["start"] >= min_clip_seconds and re.search(r"[.!?]$", segment["text"].strip()):
            groups.append(current)
            current = []
    if current:
        if groups and current[-1]["end"] - current[0]["start"] < min_clip_seconds:
            merged_duration = current[-1]["end"] - groups[-1][0]["start"]
            if merged_duration <= max_clip_seconds:
                groups[-1].extend(current)
            elif current[-1]["end"] - current[0]["start"] >= min_clip_seconds * 0.6:
                groups.append(current)
        elif current[-1]["end"] - current[0]["start"] >= min_clip_seconds * 0.6:
            groups.append(current)

    candidates = [
        _candidate(group, video_duration)
        for group in groups
        if group[-1]["end"] - group[0]["start"] >= min_clip_seconds * 0.6
        and group[-1]["end"] - group[0]["start"] <= max_clip_seconds
    ]
    chosen: list[dict] = []
    for candidate in sorted(candidates, key=lambda item: item["score"], reverse=True):
        if any(candidate["start"] < item["end"] and candidate["end"] > item["start"] for item in chosen):
            continue
        chosen.append(candidate)
        if len(chosen) >= max_clips:
            break
    return chosen
