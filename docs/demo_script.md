# Demo walkthrough

**Watch it:** [GlassBox: an AI that audits itself](https://www.loom.com/share/8ab38108eea04c638fd1ba00535dbf4f) (Loom, about 6 minutes)
· **Slides:** [glass-box-cyan-two.vercel.app/deck](https://glass-box-cyan-two.vercel.app/deck/)

Every screen below is the live system at [glass-box-cyan-two.vercel.app](https://glass-box-cyan-two.vercel.app).
Nothing is a mock-up. The API runs on a free Render instance that sleeps when idle, so open the site a minute before
you start; after that every page answers in under a second.

The console sidebar has a **Walkthrough** list with the same stops as this page, so you can follow along there.

---

## 1. The claim (landing page)

Open the site. The window in the hero is a real decision from the engine, drawn from its seven evidence sources:
credit bureau, bank statement, payslip, employer check, KYC, property valuation and the application form.

> "GlassBox decides loan applications from evidence that disagrees. Every decision carries a seven-part audit trail,
> sealed in a hash chain, and the engine learns from the loans it gets wrong."

**Notice:** the data comes from the live API, and missing documents are marked as gaps instead of being guessed.

## 2. Catching a lie (stress test)

Scroll to the stress test, or open **Console → Stress test**. Pick **Priya** (salaried, personal loan).

1. With no tricks on, the verdict is **APPROVE**.
2. Switch on **Inflated payslip**: the payslip says ₹1,10,000 a month, the bank credits show ₹66,000.
3. Add **Undisclosed EMI**: a loan left off the form.

**Notice:** the verdict changes to **ESCALATE_TO_HUMAN** and names the reason: sources disagree on income, and on the
cautious reading the loan fails the credit policy. The run is a dry run, so nothing is written to the ledger.

## 3. The decision record

Open **Console → Decisions** and pick a referred case (Walkthrough: *Conflicting sources, referred*).

- **Risk:** monotone LightGBM, calibrated, with a conformal range and the drivers that moved it.
- **What it checked about itself:** evidence, conflicts, missing evidence, the credit policy (bank rules kept in a
  separate YAML file) and the self-audit gate.
- **Evidence graph:** every driver links back to the document and provider it came from.
- **Explanation:** plain English, checked against the trace; every number in it appears in the record.

**Notice:** the engine says when it is not sure, and which missing document could change the verdict.

## 4. Outcome and blame

Walkthrough: *Default traced to a faulty source*, a loan that was approved and later went bad.

**Notice:** counterfactual replay re-runs the decision with one ingredient fixed at a time and splits the blame,
here onto the provider that reported the wrong income. That provider's learned trust drops.

## 5. Learning over 18 months

Open **Console → Learning** (Walkthrough: *18-month learning replay*). Dashed lines mark three hidden regime shifts the
engine is never told about: valuer inflation (month 5), a forged-payslip ring (month 6) and a gig-income shock (month 9).

**Notice:** the static engine's calibration error stays high while the learning engine's falls: ECE 0.080 → 0.034
over 18 months, and 0.083 → 0.022 after the shifts. Learned trust in the bad sources tracks their hidden true
reliability down. Full numbers: [results.md](results.md).

## 6. Proving nothing was edited

Open **Console → Audit ledger** (Walkthrough: *Tamper-evidence check*) and verify the chain. Your browser re-hashes
every entry and checks the Ed25519-signed checkpoint itself, without trusting the server. Then, on the landing page,
press **Flip a past decision**.

**Notice:** changing one old decision breaks every hash after it, while the real ledger stays valid.

---

## The close

> "A decision that cannot show its evidence is a guess. GlassBox shows the evidence, says when it is unsure,
> proves nothing was changed and learns from every outcome."
