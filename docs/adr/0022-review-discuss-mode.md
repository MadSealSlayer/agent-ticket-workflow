# 0022. A finding that comes back after a fix is discussed, not capped

- Status: accepted
- Date: 2026-12-09
- Amends: [0007](0007-clean-room-review-packet.md)

## Context

The review loop is: open Critical or Warning items, fix, new delta round. Sometimes the same
finding comes back round after round. The author thinks it is fixed or does not hold, and the
next reviewer cannot see why. A plain cap on rounds hands the problem to the user too early. The
backend harness tried both and chose a discussion: the agents solve the loop themselves, and the
user is asked only when they cannot.

## Decision

- A delta reviewer writes an item that is still open after the fix again with `(repeat)`.
- `accept-review` reads that tag. Its refusal then names discuss mode instead of "fix them".
- In discuss mode, the author writes one `fixed: <how>` or `disputed: <why>` line per open item,
  in order, and runs `atw review-packet --discuss <file>`. The script checks that each open item
  has exactly one answer. It copies only the item and answer pairs next to the packet, so no
  other author notes reach the reviewer. This is the one exception to 0007's "only the diff,
  the requirements and the settled decisions".
- A new reviewer replies per item, `- [x] ... resolved` or `- [ ] ... not resolved: <reason>`,
  and checks the lines changed since the last round. The reply is the next numbered report, so
  `accept-review` and the `audit` gate read it unchanged.
- A dispute that the reviewer marks resolved is recorded with `atw decide --verdict
  false-positive`, so a later round does not raise it again.
- After 5 discuss rounds with items still open, the refusal says to report them and ask the
  user. This is guidance, not a hard stop: the user can let the loop continue.
- Every delta round runs at once after a fix, without asking the user.

## Consequences

- A disputed finding ends with a recorded reason, not with silent re-fixes.
- The answers are author text in a clean-room packet. One line per item keeps that small.
- Only a delta round can be a discuss round. `--discuss` refuses `--whole` and a run without an
  earlier round that has open items.
