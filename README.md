# pmuconvert

Convert a Siemens Advanced Physio Logging DICOM to BIDS physiological recordings.
This is a reimplementation of Siemens' physioExtractor.py using modern calls to 
pydicom, a simplified interface, and generating BIDS compatible output files.

```sh
python -m pip install .
pmuconvert example/physio-01.dcm sub-01/physio/sub-01_task-rest_run-1
```

Use the same BIDS entities and directory as the associated imaging file. Omit
its suffix and extension (for example, `_bold.nii.gz`). Convert each DICOM
with the prefix of its corresponding run. The output directory is created as
needed, and existing files are protected from overwrite.

The converter detects the waveform streams in the embedded XML and derives
their sampling frequencies from the sample timestamps. Streams with the same
frequency and start time share a headerless TSV. If one column ends earlier
than another in the same file, the remaining rows use `n/a` for that column.
Streams with different frequencies or starts get separate `recording-` labels.
For the supplied examples these are `recording-puls` (200 Hz, `cardiac`) and
`recording-resp` (50 Hz, `respiratory`). Sample values retain their original
scale. Irregularly spaced streams cause an error.

`StartTime` is in seconds relative to the first logged volume. If the
associated imaging file starts later, pass that delay in seconds with
`--reference-offset`. For example, use `--reference-offset 2.4` if two
initial volumes were discarded and the TR is 1.2 seconds.

All supported nonempty waveform streams are included by default. For a scan
with disconnected inputs that still contain logged samples, select the
connected channels explicitly with `--channel PULS --channel RESP`.

The output format follows the
[BIDS physiological recordings specification](https://bids-specification.readthedocs.io/en/stable/modality-specific-files/physiological-recordings.html).
