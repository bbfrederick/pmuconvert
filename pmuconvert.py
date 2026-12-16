#!/usr/bin/env python
"""Convert Siemens Advanced Physio Logging DICOMs to BIDS recordings."""

import argparse
import csv
import gzip
import json
import math
import re
import zlib
from collections import defaultdict
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path
from xml.etree import ElementTree

from pydicom import dcmread
from pydicom.errors import InvalidDicomError


PAYLOAD_TAGS = ((0x7FE0, 0x0010), (0x7FE1, 0x1010))
TIME_UNITS = {"_TICS": 2500, "_MS": 1000}  # Microseconds per timestamp unit
DAY_US = 86_400_000_000
CHANNELS = {
    "PULS": ("cardiac", "Siemens PMU pulse oximeter"),
    "RESP": ("respiratory", "Siemens PMU respiratory sensor"),
    **{f"ECG{i}": (f"ecg{i}", f"Siemens PMU ECG channel {i}") for i in range(1, 5)},
    **{f"EXT{i}": (f"ext{i}", f"Siemens PMU external input {i}") for i in range(1, 3)},
    "PT_C": ("ptc", "Siemens cardiac Pilot Tone"),
    "PT_R": ("ptr", "Siemens respiratory Pilot Tone"),
}


@dataclass
class Stream:
    channel: str
    start_us: int
    period_us: int
    samples: list[str]


def read_xml(path):
    dataset = dcmread(path, specific_tags=list(PAYLOAD_TAGS))
    for tag in PAYLOAD_TAGS:
        element = dataset.get(tag)
        payload = element.value if element is not None else None
        if isinstance(payload, bytes) and payload.startswith(b"\x1f\x8b"):
            # Siemens may put padding after the gzip member and a NUL inside it.
            decompressor = zlib.decompressobj(wbits=31)
            xml = decompressor.decompress(payload)
            if not decompressor.eof:
                raise ValueError("Truncated gzip payload")
            root = ElementTree.fromstring(xml.rstrip(b"\x00"))
            if root.tag != "PhysioData":
                raise ValueError("Expected a Siemens PhysioData XML payload")
            return root
    raise ValueError("No gzip-compressed Siemens physiology payload found")


def timestamp(element, field):
    for suffix, scale in TIME_UNITS.items():
        value = element.get(field + suffix)
        if value is not None:
            return int(value) * scale
    raise ValueError(f"Missing {field} timestamp in {element.tag}")


def read_stream(element, channel, acquisition_us):
    previous = None
    start_us = period_us = None
    samples = []
    for sample in element.findall("PMU"):
        time_us = timestamp(sample, "TIME")
        if previous is None:
            # Use the closest clock reading across midnight.
            start_us = (time_us - acquisition_us + DAY_US // 2) % DAY_US - DAY_US // 2
        else:
            delta = time_us - previous
            if delta < -DAY_US // 2:
                delta += DAY_US
            if delta <= 0 or (period_us is not None and delta != period_us):
                raise ValueError(f"{channel} timestamps are not regularly spaced")
            period_us = delta
        previous = time_us
        value = sample.get("DATA")
        if value is None or not math.isfinite(float(value)):
            raise ValueError(f"{channel} contains an invalid sample value")
        samples.append(value)
    if period_us is None:
        raise ValueError(f"{channel} needs at least two samples to determine its rate")
    return Stream(channel, start_us, period_us, samples)


def recordings(root, channels):
    volume = root.find("./VolumeAcquisitionDescription/Volume")
    if volume is None:
        raise ValueError("No first volume timestamp for BIDS StartTime")
    acquisition_us = timestamp(volume, "ACQUISITION_TIME")
    groups = defaultdict(list)
    found = set()
    for element in root.findall("PhysioStream"):
        channel = element.get("TYPE")
        if channel not in CHANNELS or (channels and channel not in channels):
            continue
        if element.find("PMU") is None:
            continue
        if channel in found:
            raise ValueError(f"Multiple nonempty {channel} streams")
        found.add(channel)
        stream = read_stream(element, channel, acquisition_us)
        groups[stream.period_us, stream.start_us].append(stream)
    if channels and (missing := set(channels) - found):
        raise ValueError(f"Requested channels are absent or empty: {', '.join(sorted(missing))}")
    if not groups:
        raise ValueError("No supported physiology streams found")
    return list(groups.values())


def write_recordings(prefix, groups, reference_offset):
    outputs = []
    for streams in groups:
        label = "".join(stream.channel.lower().replace("_", "") for stream in streams)
        stem = f"{prefix}_recording-{label}" if len(groups) > 1 else str(prefix)
        outputs.append((Path(f"{stem}_physio.json"), Path(f"{stem}_physio.tsv.gz")))

    for pair in outputs:
        for path in pair:
            if path.exists():
                raise FileExistsError(f"Output already exists: {path}")
    prefix.parent.mkdir(parents=True, exist_ok=True)

    created = []
    try:
        for streams, (sidecar, table) in zip(groups, outputs):
            columns = [CHANNELS[stream.channel] for stream in streams]
            metadata = {
                "SamplingFrequency": 1_000_000 / streams[0].period_us,
                "StartTime": round(streams[0].start_us / 1_000_000 - reference_offset, 6),
                "Columns": [name for name, _ in columns],
                "Manufacturer": "Siemens",
            }
            for name, description in columns:
                metadata[name] = {"Description": description}
            with gzip.open(table, "xt", encoding="utf-8", newline="") as file:
                created.append(table)
                writer = csv.writer(file, delimiter="\t", lineterminator="\n")
                writer.writerows(zip_longest(*(s.samples for s in streams), fillvalue="n/a"))
            with sidecar.open("x", encoding="utf-8") as file:
                created.append(sidecar)
                json.dump(metadata, file, indent=2, allow_nan=False)
                file.write("\n")
    except (OSError, ValueError):
        for path in created:
            path.unlink(missing_ok=True)
        raise
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dicom", type=Path, help="Siemens physiology DICOM")
    parser.add_argument(
        "output_prefix", type=Path,
        help="Path and matching BIDS entities, for example sub-01/func/sub-01_task-rest_run-1",
    )
    parser.add_argument(
        "--channel", action="append", choices=CHANNELS,
        help="Include only this source channel (repeat for multiple channels)",
    )
    parser.add_argument(
        "--reference-offset", type=float, default=0.0, metavar="SECONDS",
        help="Time from first logged volume to first retained imaging volume (default: 0)",
    )
    args = parser.parse_args()
    if not re.fullmatch(r"sub-[a-zA-Z0-9]+(?:_[a-zA-Z0-9]+-[a-zA-Z0-9]+)*",
                        args.output_prefix.name) or "_recording-" in args.output_prefix.name:
        parser.error("output prefix must contain matching BIDS entities without a suffix or recording entity")
    if not math.isfinite(args.reference_offset):
        parser.error("reference offset must be finite")

    try:
        groups = recordings(read_xml(args.dicom), args.channel)
        outputs = write_recordings(args.output_prefix, groups, args.reference_offset)
    except (OSError, InvalidDicomError, ValueError, ElementTree.ParseError, zlib.error) as error:
        parser.exit(1, f"pmuconvert: {error}\n")

    for pair in outputs:
        for path in pair:
            print(path)


if __name__ == "__main__":
    main()
