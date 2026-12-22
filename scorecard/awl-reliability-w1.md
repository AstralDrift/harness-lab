# Awl reliability trials · 20 December 2026

**Correction, 2026-12-22.** Two misses below were not awl's. In `d165-t1-b` (constraints-scheduling) and `p136-t1-c` (large-scale-text-editing) the verifier's own download timed out, so no test ran and the reward stayed 0. `score.py` now lists both as gaps, and each job reads 9 of 9 with one gap. The deadline arm therefore has no graded miss on constraints-scheduling, and the conclusions drawn from either miss do not hold. The table keeps the numbers as first recorded.

Muse Glimmer Q4_K, xhigh, 524288-token server slot. Terminal-Bench 2.1 wide10 tuning tasks, one attempt per task per arm, one slot. No confirmation or held-out tasks. Control is awl 29981ce. A and C are controls. B changes one setting or patch. The second g202 block reuses the preceding C as its initial control, counted once here.

| Batch | Solved | Calls | Model seconds | Output tokens | Repeat events | Late calls | Misses |
|---|---:|---:|---:|---:|---:|---:|---|
| d165-t1-a | 10/10 | 183 | 901.27 | 118975 | 0 | 0 | — |
| d165-t1-b | 9/10 | 161 | 819.72 | 108164 | 0 | 0 | constraints-scheduling |
| d165-t1-c | 10/10 | 197 | 849.73 | 111990 | 0 | 0 | — |
| g202-t1-a | 9/10 | 180 | 719.89 | 95933 | 0 | 0 | kv-store-grpc |
| g202-t1-b | 10/10 | 168 | 722.9 | 96091 | 0 | 0 | — |
| g202-t1-c | 10/10 | 212 | 903.94 | 121774 | 0 | 0 | — |
| g202-t2-b | 10/10 | 224 | 1012.83 | 130994 | 0 | 0 | — |
| g202-t2-c | 9/10 | 166 | 731.62 | 95254 | 0 | 0 | query-optimize |
| p136-t1-a | 10/10 | 165 | 784.88 | 104081 | 0 | 0 | — |
| p136-t1-b | 9/10 | 173 | 833.64 | 107242 | 0 | 0 | query-optimize |
| p136-t1-c | 9/10 | 210 | 889.77 | 113946 | 0 | 0 | large-scale-text-editing |
| r202-t1-a | 8/10 | 222 | 890.87 | 119893 | 0 | 0 | large-scale-text-editing, query-optimize |
| r202-t1-b | 9/10 | 212 | 969.97 | 126280 | 0 | 0 | large-scale-text-editing |
| r202-t1-c | 9/10 | 191 | 947.7 | 128392 | 0 | 0 | kv-store-grpc |
| r202-t2-a | 10/10 | 175 | 774.81 | 101301 | 0 | 0 | — |
| r202-t2-b | 10/10 | 176 | 839.66 | 109932 | 0 | 0 | — |
| r202-t2-c | 9/10 | 237 | 1020.87 | 136187 | 0 | 12 | overfull-hbox |

## Decisions

- r202 is the first bash repetition detector. Count 12 calls after the overfull-hbox timeout in r202-t2-c. Those 37.704 model seconds were matched to awl request timestamps before trial completion. The reward stays zero.
- d165 is AWL_TB_DEADLINE=on. Keep off by default. The deadline arm missed one scheduling task between perfect controls. No causal inference from one attempt.
- p136 is AWL_PLAN=on. The enabled schema included then but none of 134 bash calls used it. Keep off.
- g202 is the third detector. Two 10/10 runs without activation do not show recovery. A legitimate 56.7 KB heredoc was blocked in all three offline replays. Reject that revision.
- Repeated attempts on the same ten tasks are correlated. These exploratory results do not measure performance on unseen tasks. No candidate promoted.

## Detector review

The second candidate stopped 65–4096 byte repeating units but discarded a legitimate 20,250-byte heredoc. The third relaxed long-period detection to 48 KiB. Its separate 56,700-byte false positive rules it out despite the two perfect live samples. The narrow implementation also discarded a 20,000-byte payload with a 16-byte period.

Revision 4 tried to recognize likely shell heredoc headers. Its mock used a literal newline instead of the encoded tool arguments. Revision 5 fixed the fixture and scanner. It passed 17 synthetic checks including legitimate data up to 98 KB, bounded recovery and no additional requests on healthy mock paths. Two additional checks failed. A loop after a closing delimiter was missed. A 20 KB quoted printf payload was discarded. Keep these as blockers before any default change. Only revisions 1 and 3 ran on the wider tasks.

## Backlog ordered by evidence

1. [Measurement and call counts](https://github.com/AstralDrift/awl/issues/203). Keep paired controls, dispatch and side-effect checks, and explicit separation of metered work after timeouts. Require actual trigger evidence.
2. [Verification quality](https://github.com/AstralDrift/awl/issues/204). Three SQL misses in 17 batches. A seeded replay of six recorded SQL texts against five small databases found one wrong result. The fixture does not explain the other misses. Investigate boundary tests without adding a mandatory turn.
3. [Runaway recovery](https://github.com/AstralDrift/awl/issues/202). Address both remaining counterexamples and measure recovery without dropping legitimate writes.
4. [Build and test findings](https://github.com/AstralDrift/awl/issues/183). Measure whether actionable output reduces repeated commands.
5. Defer reread suppression. Only 2 of 258 explicit read calls repeated identical arguments within a session, and those files may have changed. No default change to deadlines or planning.

The 170 tuning trials represent 17 batches on ten tasks. Three misses on large-scale text editing also merit a trajectory review. Results exclude smoke, local reviewer requests and synthetic replays.

## Closeout

The final offline candidate in the separate awl-w1-v5 checkout passed 285 unit tests, lint, release checks, 312 end-to-end checks, 586 interactive assertions within that suite and 36 embedding checks. The hostname fixture was unavailable. Lint skipped its unchanged self-test. These passes do not override the two independent counterexamples. The detector remains experimental.

In 17 large-text-editing task traces, the last visible macro listings preserved the requested leading colons in 14/14 passes and 1/3 misses. Two misses omitted them despite reports of identical output. This correlation suggests testing exact-format adherence alongside functional verification. A fresh, easy two-line formatting pilot passed with and without the reminder (3, 3, 2 requests in control, reminder, control). No prompt change is justified yet. See [#113](https://github.com/AstralDrift/awl/issues/113).

Reproduce measurements with `python3 scripts/measure.py wide10-glimmer-awl-r202-t2-c wide10`, replacing the suffix with any batch ID in the table. Private replay logs and patch manifests are in `climbs/w1/`.

### Exact-format pilot for #113

A synthetic release manifest required literal tabs and a space on each side of every colon. The first ten attempts across two prompt comparisons missed the byte check. In a separate alternating series on the same fixture, we asked Glimmer to translate each literal constraint into an executable assertion and check the separator bytes in the generation command.

| Prompt | Exact matches | Calls per attempt | Mean completion tokens |
|---|---:|---:|---:|
| Control | 0/3 | 2.33 | 536 |
| Executable assertions | 2/2 | 3 | 3,293 |

All five processes exited successfully. The independent byte check exposed the difference. The intervention used over six times the output tokens on one repeated fixture. Test a shorter, targeted check on fresh fixtures before considering any default change. These attempts are separate from the 170 tuning trials.

### Original W1 baseline

The earlier four-harness run completed all 40 attempts with no coverage gaps. Awl b0041d3 used the fewest calls and generated the most output tokens. Keep model time and generated tokens visible when optimizing call count.

| Harness | Solved | Calls | Output tokens | Model seconds |
|---|---:|---:|---:|---:|
| Pi | 8/10 | 251 | 149,312 | 1,089 |
| Oppi | 10/10 | 274 | 200,298 | 1,500 |
| goose | 10/10 | 297 | 200,517 | 1,528 |
| awl | 8/10 | 140 | 279,466 | 1,472 |
