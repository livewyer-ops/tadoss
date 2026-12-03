"""Test data profiles shared by the benchmark and the cluster qualification driver.

A profile fixes the payload schema, a pool of payloads and the event timing, so
seeding, the k6 workload and fault ledgers write the same shapes of data.
Payloads are random, so PostgreSQL cannot compress them away, and seeded, so
the same profile always produces the same dataset.

Timing is in frames at ``rate``. Event ``i`` starts at ``i * stride`` frames
and lasts ``durations[i % len(durations)]`` frames, so a duration longer than
``stride`` overlaps the next event. ``workload.js`` mirrors ``timerange``.
"""

import json
import random
import string

DRAFT = "https://json-schema.org/draft/2020-12/schema"
POOL_SIZE = 256
VECTOR_DIMENSIONS = 768
ROLES = ["presenter", "guest", "reporter", "unknown"]
LANGUAGES = ["en-GB", "en", "cy", "gd"]
# 2 to 4 seconds at 25 fps on a 4-second stride; every tenth event lasts 6
# seconds and overlaps its successor, as speech-to-text sentences can.
SPEECH_TIMING = {
    "rate": [25, 1],
    "stride": 100,
    "durations": [50, 62, 75, 88, 100, 55, 70, 85, 95, 150],
    "edit_rate": {"numerator": 25, "denominator": 1},
}
SECOND_TIMING = {"rate": [1, 1], "stride": 1, "durations": [1], "edit_rate": None}

SCHEMAS = {
    "baseline": {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
        "additionalProperties": False,
    },
    # The TADS specification's own example (api/examples/schema-put.json).
    "transcript": {
        "$schema": DRAFT,
        "title": "Simple transcription",
        "description": "Simple transcription data",
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "text": {"description": "The transcription text", "type": "string"}
        },
    },
    "annotation": {
        "$schema": DRAFT,
        "title": "Speaker-attributed caption",
        "type": "object",
        "additionalProperties": False,
        "required": ["speaker", "text", "confidence"],
        "properties": {
            "speaker": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "role"],
                "properties": {
                    "id": {"type": "string", "pattern": "^spk-[0-9]{3}$"},
                    "role": {"enum": ROLES},
                },
            },
            "text": {"type": "string", "maxLength": 500},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "language": {"type": "string", "pattern": "^[a-z]{2}(-[A-Z]{2})?$"},
            "words": {
                "type": "array",
                "maxItems": 100,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["start", "end", "word"],
                    "properties": {
                        "start": {"type": "number", "minimum": 0},
                        "end": {"type": "number", "minimum": 0},
                        "word": {"type": "string"},
                    },
                },
            },
        },
    },
    "vector": {
        "$schema": DRAFT,
        "title": "Embedding",
        "type": "object",
        "additionalProperties": False,
        "required": ["model", "embedding"],
        "properties": {
            "model": {"type": "string"},
            "embedding": {
                "type": "array",
                "minItems": VECTOR_DIMENSIONS,
                "maxItems": VECTOR_DIMENSIONS,
                "items": {"type": "number"},
            },
        },
    },
}
TIMING = {
    "baseline": SECOND_TIMING,
    "transcript": SPEECH_TIMING,
    "annotation": SPEECH_TIMING,
    "vector": SECOND_TIMING,
}
PROFILES = list(SCHEMAS)


def sentence(rng, low, high):
    """Random lowercase words, low to high characters long."""
    target, words = rng.randint(low, high), []
    while len(" ".join(words)) < target:
        words.append("".join(rng.choices(string.ascii_lowercase, k=rng.randint(2, 9))))
    return " ".join(words)[:target].rstrip() + "."


def payload(profile, rng, payload_bytes):
    if profile == "baseline":
        return {"text": "x" * payload_bytes}
    if profile == "transcript":
        return {"text": sentence(rng, 50, 300)}
    if profile == "annotation":
        text = sentence(rng, 20, 200)
        # Word timings fit the shortest speech event, so no caption outlasts its event.
        limit = min(SPEECH_TIMING["durations"]) / SPEECH_TIMING["rate"][0]
        steps = [rng.uniform(0.15, 0.6) for _ in text.split()]
        scale = min(1.0, limit / sum(steps))
        words, clock = [], 0.0
        for word, step in zip(text.split(), steps, strict=True):
            start, clock = clock, clock + step * scale
            words.append(
                {"start": round(start, 3), "end": round(clock, 3), "word": word}
            )
        return {
            "speaker": {
                "id": f"spk-{rng.randrange(1000):03d}",
                "role": rng.choice(ROLES),
            },
            "text": text,
            "confidence": round(rng.random(), 3),
            "language": rng.choice(LANGUAGES),
            "words": words[:100],
        }
    return {
        "model": f"qualification-{VECTOR_DIMENSIONS}",
        "embedding": [round(rng.uniform(-1, 1), 7) for _ in range(VECTOR_DIMENSIONS)],
    }


def dataset(profile, payload_bytes=64):
    """Schema, timing and payload pool, as stored in a qualification fixture."""
    rng = random.Random(profile)  # noqa: S311 - repeatable test data, not secrets
    count = 1 if profile == "baseline" else POOL_SIZE
    return {
        "profile": profile,
        "schema": SCHEMAS[profile],
        **TIMING[profile],
        "payloads": [payload(profile, rng, payload_bytes) for _ in range(count)],
    }


def largest_payload(data):
    return max(len(json.dumps(p, separators=(",", ":"))) for p in data["payloads"])


def timestamp(frames, rate):
    numerator, denominator = rate
    total = frames * denominator
    return f"{total // numerator}:{(total % numerator) * 1_000_000_000 // numerator}"


def timerange(data, index, overlap=True):
    duration = data["durations"][index % len(data["durations"])]
    if not overlap:
        duration = min(duration, data["stride"])
    start = index * data["stride"]
    rate = data["rate"]
    return f"[{timestamp(start, rate)}_{timestamp(start + duration, rate)})"


def span(data, first, last):
    """The timerange from event first's start to event last's start."""
    rate, stride = data["rate"], data["stride"]
    return f"[{timestamp(first * stride, rate)}_{timestamp(last * stride, rate)})"


def track_fields(data):
    return {"edit_rate": data["edit_rate"]} if data["edit_rate"] else {}
