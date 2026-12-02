# Demo script (5 minutes)

A walkthrough for judges. Every screen is the live system; nothing is a mock-up.

**0:00 Overview: the claim.** "GlassBox decides loan applications from messy, multi-source evidence. Every decision
carries a seven-part audit trail, sealed in a hash chain, and the engine learns from what happens afterwards." Point at the
chain pill in the top bar (verified, N entries) and the replay tiles: after hidden regime shifts, calibration error falls
from 0.083 to 0.025 and net value rises.

**0:45 Build an applicant: conflicting evidence.** Decide → Build an applicant → tick **Inflated payslip** → Decide.
- The verdict is **Escalate to human**, and the header shows the engine alone would have approved.
- The explanation carries a ✓ *fact-checked* badge: every number in it was verified against the trace.
- Tab 4 shows three providers disagreeing on income, which one won and why, and that the conflict is severe.
- Tab 5 shows the policy rule that forced the referral.

**1:45 Missing evidence that matters.** Overview → *Missing evidence that matters*. Tab 4: the missing document is
marked **could change the verdict**, with the range of verdicts it produces and the exact request to send.

**2:15 What-if.** On any decision, scroll to *What if…?*: waive the binding rule or lower the bureau score and run it.
The verdict and confidence change, and the page notes that nothing was written to the ledger.

**2:45 Outcome and error attribution.** Overview → *Caught out by a lying source*. Tab 7: the loan went bad, and
counterfactual replay splits the blame: a bank-data gateway misreported income, the payslip was missing, the income conflict
was resolved the wrong way. The source audit below feeds the provider's learned trust. In the evidence graph, red edges run
from the blamed nodes to the outcome.

**3:30 Learning.** Learning page: dashed lines mark the hidden regime shifts. Show calibration error falling for
GlassBox but not the static engine, learned trust in `valuer_east` and `salary_slip_upload` tracking their hidden true
reliability down, and the policy recommendations that wait for human approval.

**4:15 Tamper evidence.** Audit trail → **Tamper with a copy**: one past verdict is flipped in an in-memory copy and
verification fails at that exact entry, while the real ledger still verifies.

**4:45 Close.** "Evidence, reasoning, uncertainty, conflicts, policy, decision, outcome: every decision, machine-readable,
tamper-evident, and it gets better from its own mistakes." Mention the API at `/docs`.
