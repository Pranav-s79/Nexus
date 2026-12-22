# Documentation

Start with the [project README](../README.md).

## The finished system

| Document | Read it for |
|---|---|
| [CPU](CPU.md) | Threads, pipeline, supported instructions, serial commands |
| [CPU-to-MAC design note](INTEGRATION.md) | MAC addresses, worked example, classifier, board results |
| [Development](DEVELOPMENT.md) | Building, testing, loading the board, known traps |
| [Architecture contract](ARCHITECTURE.md) | Approved decisions and working configuration |
| [Specification](SPECIFICATION.md) | Research questions and the original experimental plan |

`architecture.html` and `blocks/` are an illustrated tour with one page per hardware block.
GitHub shows HTML files as source, so open them from a local copy.
`blocks/results.html` is the log of experiments and independent reviews.

## Lab notes

Records of individual experiments, including the ones that failed.

| Topic | Notes |
|---|---|
| ALU packing | [Backend](experiments/V1_BACKEND.md), [queue and logic experiments](experiments/V1_EXPERIMENT.md) |
| MAC designs | [Index](experiments/MAC.md), [comparison of multiplier types](experiments/MAC_ABLATION.md), [design-space study](experiments/MAC_DSE.md), [routing](experiments/MAC_ROUTING.md) |
| CPU frontend | [Building blocks](experiments/FRONTEND.md) |
| Serial link | [MAC lab protocol](experiments/TRANSPORT.md), [debugging a silent board](experiments/UART_DEBUG.md) |

LUT and timing figures for packing builds made before 21 December 2026 are withdrawn, because
those builds did not compute additions in hardware. Their cycle counts are unaffected.
