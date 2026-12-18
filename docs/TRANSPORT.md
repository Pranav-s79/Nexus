# MAC lab protocol v1

Basys 3 USB serial, 115200 baud, 8N1. Center button resets the lab.
Use one outstanding frame. Send 18 bytes in order
`A5 01 0C command sequence payload[12] xor`. Last byte is XOR of
the first 17. All multibyte fields are little endian. Responses echo
command and sequence with the same envelope. Command FF means rejection.
Invalid version, length, stop bit, checksum or an inter-byte timeout
discards the frame. Wait for idle before resynchronizing. On timeout
restart the entire experiment with RESET to avoid duplicate accumulation.

* 0 RESET flushes batch and state. Returns the 32-bit build ID.
* 1 LOAD appends one operand pair. Payload is uint32 A, uint32 B,
  uint8 context, uint8 control (action in bits 1:0, signed in bit 2),
  uint16 tag. Reserved bits must be zero. Capacity 16. Returns fill count.
* 2 RUN replays 1–16 entries, replying after drain with uint32 cycles
  followed by uint8 completion count. Each edge from first presentation to
  final completion inclusive counts once. Serial transfers are excluded.
* 3 GET takes a zero-based index in byte zero. Returns uint32 result,
  uint16 tag, uint8 context and uint8 flags (error bit 0, wide bit 1).
* 4 NEXT discards input and output buffers but retains accumulator state.

Send zero in unused request bytes. Expect zero padding in responses.
Use unique tags in each batch. Issue groups may cross LOAD boundaries.
The first board build targets B5. A one-entry batch is single-step mode.
