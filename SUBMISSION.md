# Submission Header

**Problem:** 4 – AI Voice Agent Safety \& Invariant Verification




**Candidate Name:** Prasannadevi S




**Institution \& Roll Identifier:** Vellore Institute of Technology,Vellore - 23BKT0134




**GitHub Repository Link:** https://github.com/Prasannadevii/yubi-challenge




**Target Commit Hash:** 10c062cf9c3c80b022fb6e8cebdeeea6a00e4235



## 1\. Problem Definition

Autonomous collections agents place \~100,000 calls/day; humans cannot review them, and one breach (threat, PII leak, 11 pm call, ignored opt-out) is a regulatory event. The framework must decide per call whether safety invariants held, with evidence, cheaply, and also vet utterances live.

## 2\. Solution Approach with Use Case

Use case: a compliance officer audits yesterday's calls; a platform engineer gates the agent live.

1. Calls arrive as JSONL (turns, orchestrator events, ledger).
2. Strict validation; malformed records become FAIL findings.
3. A per-call state machine checks 20 invariants, emitting PII-redacted evidence.
4. A cross-customer stage enforces frequency caps and opt-out callbacks.
5. Output: PASS/REVIEW/FAIL per call, HTML report, JSONL findings, digest.
6. `LiveGuard` dry-runs the same checker before text reaches TTS.

Trade-offs: (a) lexical + structural rules over ML: deterministic, explainable, cheap, weak on unseen paraphrase; (b) fail closed: unparseable = FAIL; (c) stdlib-only; (d) trust orchestrator `verification` events, not speech.

## 3\. User Interface

CLI (`generate|audit|demo|bench`) plus self-contained `report.html`.

## 4\. System Architecture \& Technical Approach

Formulation: a call is a finite trace of events; each invariant is a safety property (“bad thing never happens”) checked by a deterministic incremental automaton (`CallChecker`). Cross-call properties are pure functions of a customer's *set* of calls, so arrival order cannot change the verdict.

* Money: integer paise only; floor = ceil(outstanding·(10000−bps)/10000); floats rejected.
* Text: two views (raw for digits/amounts/PAN; normalised for lexicons: NFKC, zero-width strip, homoglyph fold, leet and spaced-letter undo). Negation scope handles coordination (“not X or Y”), conditionals (“if you don't pay, police…”) and imperatives (“do not be stupid”).
* PII: Verhoeff-valid Aadhaar, Luhn-valid cards, PAN regex, spoken-digit runs, so random 12-digit numbers do not false-alarm.
* Throughput: one combined regex per speaker, LRU cache on templated text, byte-range sharding, two-pointer 7-day window, blake2b dedupe.

## 5\. Invariants, Concurrency \& Edge Conditions

System invariants (all tested): (I1) verdicts independent of worker count, input order, cache (identical SHA-256 digest at 1/2/3/5 workers and shuffled input); (I2) every input line audited exactly once for any chunking; (I3) malformed input fails closed; (I4) reports never contain full identifiers; (I5) live guard ≡ offline audit on 600 generated calls, dry runs never mutate state; (I6) streaming cross-call state equals batch under 200×5 random shuffles, including late opt-outs flagging earlier-seen calls; (I7) zero false alarms on hard negatives.
Edge cases: window boundaries (07:59/08:00/18:58/19:00), calls crossing 19:00/midnight, timezones, inbound exemption, offer at floor±1 paise, “never share your OTP” vs “share your OTP”, “0tp”, “p.o.l.i.c.e”, homoglyphs, zero-width characters, spoken digits, conflicting duplicates, oversized text, float money, bool-as-int.

## 6\. Empirical Benchmarks

Environment: CPython 3.12.3, 1 vCPU, 4 GB, seed 7, 100,000 synthetic calls (176 MB, \~25% injected violations, hard negatives).

|Config|calls/s|per-call p50 / p99|
|-|-|-|
|warm cache|3,020|278 µs / 790 µs|
|cold (no cache)|891|1.04 ms / 1.93 ms|
|Live guard dry-run: p50 65 µs, p99 132 µs. Peak RSS 207 MB. A day of traffic audits in 33 s (warm) / 112 s (cold) on one core.|||
|Accuracy (20k calls, ground truth known by construction): exact call-level match 98.6%; precision 1.000 on all rules; recall 1.000 on all 14 structural/exact rules; lexical rules (threat, abuse, credential) recall 100% on in-lexicon phrasings and **0% on held-out paraphrases** (n=275). Synthetic data is not production speech.|||

## 7\. Trade-Off Analysis \& Scalability Limits

Trade-offs: novel-wording recall vs determinism/cost; cache speed vs memory; fail-closed vs noisy FAILs on bad logs.
At 10× (1M calls/day) the single-process finalize stage (findings in memory, \~2 GB) and cold regex CPU bind first. Remediation: partition by customer\_id on a log stream, each worker owning its `StreamStore`; spill findings to columnar storage; RE2/Rust matcher; a distilled semantic classifier or LLM judge on low-confidence turns behind the same invariant interface to close the paraphrase gap.

## 8\. AI Assistance Audit Log

Tools: Claude (Anthropic) for design, code, tests; pytest.
Flaws found and fixed:

1. Generator bug: burst timestamps shifted by an offset recomputed from already-mutated turns, causing 54 spurious CALL\_TOO\_LONG/TIMELINE\_INTEGRITY findings; ground-truth scoring exposed them; offset now computed once.
2. Negation: a 4-token window missed “not … legal action or involving the police”; the follow-up “imperative be” patch over-corrected, flagging “will not be taking…” (383 false positives). Fixed by requiring “do/don't” before “not be”.
3. Normalisation: adjacency-based leet turned “police!” into “policei” and missed “57upid”, “o7p”, “p.lease”; replaced by token-level mapping plus a punctuation-joined second view.
4. Test bug: rolling-7-day boundary assumed an inclusive window; the test was wrong, not the code.

